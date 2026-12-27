"""Живой замер нового движка помощника на наборе разговоров, со своим счётчиком денег (22.12.2026).

⚠️ ПО УМОЛЧАНИЮ — ПОДМЕННАЯ МОДЕЛЬ И 0 ₽. Живой режим включают три вещи сразу: `--live`,
`--approval "<кто и когда разрешил>"` с потолком `--cap-rub` и `ASSISTANT_LIVE_APPROVED=1` в окружении.
`--plan` ничего не вызывает и печатает смету.

    manage.py assistant_live_run --scenarios set.jsonl --out DIR --ledger ledger.jsonl [--groups a,b]
        [--plan] [--live --cap-rub N --approval "..."] [--provider glm|deepseek|openrouter] [--no-web]

Сравнить модели: `--provider` и переменные ASSISTANT_AGENT_MODEL, ASSISTANT_EFFORT. `--no-web` убирает интернет,
чтобы модели отвечали в равных условиях и поиск не попадал в цену.

Деньги. Все платные обращения помощника (модель и поиск) проходят через `meter.hold`; счётчик стоит на
нём. До вызова в журнал-файл пишется верхняя оценка, после реплики — настоящая цена. Сумма с открытыми
оценками не может превысить потолок: такой вызов не начинается, и прогон останавливается. Журнал общий
для всех запусков и лежит вне базы. Всё, что прогон записал в базу, откатывается.

Сценарий (JSONL): {"id", "group", "turns": [...], "expect", "files"?: [пути к картинкам первой реплики]}.
Проверки команды грубые: вызван ли интернет, есть ли сноска, держится ли тур, нет ли сырой разметки.
Смысл ответов человек читает сам: `read.md`.
"""
import json
import os
import statistics
import time
import uuid
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from django.test import Client, override_settings

from catalog.assistant import agent, meter, prompts, tools
from problems.ai import core, talk

from .assistant_live_ab import Ledger as _Ledger
from .assistant_live_ab import StopBudget, sha_of

#: Поставщики, у которых есть поток с инструментами (`converse`).
LIVE_PROVIDERS = ('glm', 'deepseek', 'openrouter')
#: Смета: (обычно, с запасом) кругов на реплику, токенов ответа вместе с рассуждением, поисков в группе web_yes.
ROUNDS, REPLY_TOKENS, SEARCHES = (3, 5), (1500, 4000), (1, 3)


class Ledger(_Ledger):
    """Тот же журнал-файл, что у прежнего A/B: один потолок, без этапов."""

    def __init__(self, path, cap_rub):
        super().__init__(path, cap_rub, 'agent', cap_rub)


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = 'Живой замер нового движка помощника (по умолчанию подменная модель, 0 ₽).'

    def add_arguments(self, p):
        p.add_argument('--scenarios', required=True)
        p.add_argument('--out', required=True)
        p.add_argument('--ledger', required=True)
        p.add_argument('--groups', default='')
        p.add_argument('--ids', default='')
        p.add_argument('--plan', action='store_true')
        p.add_argument('--live', action='store_true')
        p.add_argument('--approval', default='')
        p.add_argument('--cap-rub', type=Decimal, default=None)
        p.add_argument('--provider', default='glm', choices=LIVE_PROVIDERS)
        p.add_argument('--no-web', action='store_true')

    def handle(self, *args, **o):
        with open(o['scenarios'], encoding='utf-8') as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        groups, ids = (set(filter(None, (o[k] or '').split(','))) for k in ('groups', 'ids'))
        rows = [r for r in rows if (not groups or r['group'] in groups) and (not ids or r['id'] in ids)]
        self.rate = Decimal(str(settings.ASSISTANT_RUB_PER_USD))
        if o['plan']:
            return self._plan(rows)
        self.live = o['live']
        if self.live and (not o['approval'] or not o['cap_rub'] or os.environ.get('ASSISTANT_LIVE_APPROVED') != '1'):
            raise CommandError('Живой режим: нужны --approval, --cap-rub и ASSISTANT_LIVE_APPROVED=1.')
        self.ledger = Ledger(o['ledger'], Decimal(str(o['cap_rub'] or 0)))
        os.makedirs(o['out'], exist_ok=True)
        done, self.stopped = [], ''
        name = o['provider'] if self.live else 'fake'
        flags = dict(WECO_ASSISTANT='staff', ASSISTANT_ENGINE='agent', ASSISTANT_PROVIDER=name, AI_PLACEHOLDER=False,
                     ASSISTANT_WEB=self.live and not o['no_web'], ASSISTANT_MEDIA=True, ASSISTANT_DAY_LIMIT=10 ** 6,
                     ASSISTANT_HEAVY_DAY_LIMIT=10 ** 6, ASSISTANT_VISION_DAY_LIMIT=10 ** 6,
                     LEGAL_ENFORCEMENT_ENABLED=False, ONBOARDING_ENABLED=False, SCRAPE_GUARD_ENABLED=False,
                     ALLOWED_HOSTS=['testserver', 'localhost'])
        if not self.live:
            flags.update(ASSISTANT_FAKE_FOR='all')
        try:
            with override_settings(**flags), mock.patch.object(meter, 'hold', self._hold(meter.hold)), \
                    mock.patch.object(core, 'converse', self._timed(core.converse)), transaction.atomic():
                for row in rows:
                    done += self._talk(row)
                    if self.stopped:
                        break
                raise _Rollback()
        except _Rollback:
            pass
        self._write(o['out'], done, o)

    # ── Деньги ────────────────────────────────────────────────────────

    def _hold(self, original):
        def hold(amount, turn=None):
            try:
                self._open.append(self.ledger.reserve(Decimal(str(amount)) * self.rate, 'agent', self._id, self._n))
            except StopBudget as exc:
                self.stopped = str(exc)
                raise meter.OverBudget()
            return original(amount, turn=turn)
        return hold

    def _timed(self, original):
        """Круги реплики: когда пришёл первый текст, сколько длился круг, сколько в нём рассуждения."""
        def converse(*args, **kwargs):
            started, cell = time.monotonic(), {'text': None, 'calls': [], 'think': 0, 'out': 0, 'in': 0, 'cached': 0}
            self._rounds.append(cell)
            pieces = original(*args, **kwargs)
            try:
                for kind, value in pieces:
                    if kind == 'text' and cell['text'] is None:
                        cell['text'] = round(time.monotonic() - started, 2)
                    if kind == 'end':
                        cell.update(calls=[[c['name'], c['arguments'][:300]] for c in value.tool_calls or []],
                                    think=value.reasoning_tokens, out=value.output_tokens, cached=value.cache_read_tokens,
                                    **{'in': value.input_tokens})
                    yield kind, value
            finally:
                cell['seconds'] = round(time.monotonic() - started, 2)
                pieces.close()
        return converse

    def _settle(self, before):
        """Настоящая цена реплики по журналу расхода. Обрыв без ответа поставщика остаётся по оценке сверху."""
        from problems.models import AssistantReservation

        rub = ((self._logged() - before) * self.rate).quantize(Decimal('0.0001'))
        if AssistantReservation.objects.filter(unsettled=True, closed=False).exists():
            AssistantReservation.objects.filter(unsettled=True).update(closed=True)
            return sum((Decimal(r['rub']) for r in self.ledger._rows() if r.get('id') in self._open
                        and r['event'] == 'reserve'), Decimal('0'))
        for n, rid in enumerate(self._open):
            self.ledger.settle(rid, rub if n == 0 else Decimal('0'), simulated=not self.live)
        return rub

    @staticmethod
    def _logged():
        from problems.models import AiUsageLog

        return Decimal(AiUsageLog.objects.exclude(provider='fake').aggregate(s=Sum('cost_usd'))['s'] or 0)

    def _plan(self, rows):
        turns = sum(len(r['turns']) for r in rows)
        web = sum(len(r['turns']) for r in rows if r['group'] == 'web_yes')
        base = talk.chars_of([{'role': 'system', 'content': prompts.AGENT}], list(tools.SPECS.values()))
        price = settings.AI_PRICES[settings.ASSISTANT_AGENT_MODEL]
        out = []
        for n, extra in ((0, 4000), (1, 12000)):
            tokens = talk.tokens(base + extra) * ROUNDS[n]
            usd = (tokens * price[0] + REPLY_TOKENS[n] * price[-1]) / 10 ** 6 * turns
            usd += web * SEARCHES[n] * float(settings.ASSISTANT_WEB_PRICE_USD or 0)
            out.append(round(usd * float(self.rate)))
        self.stdout.write('Модель %s. Разговоров %d, реплик %d. Ожидаемо около %d ₽, с запасом до %d ₽. '
                          'Постоянная часть запроса %d знаков.' % (settings.ASSISTANT_AGENT_MODEL, len(rows), turns,
                                                                  out[0], out[1], base))

    # ── Разговоры ─────────────────────────────────────────────────────

    def _talk(self, row):
        from django.contrib.auth import get_user_model

        cache.clear()
        user = get_user_model().objects.create_user('live_%s' % uuid.uuid4().hex[:10], is_staff=True)
        client = Client()
        client.force_login(user)
        thread, out = str(uuid.uuid4()), []
        for n, text in enumerate(row['turns'], 1):
            self._id, self._n, self._open, self._rounds = row['id'], n, [], []
            before, started = self._logged(), time.monotonic()
            refs = [self._upload(client, thread, path) for path in (row.get('files') or [])] if n == 1 else []
            got = self._say(client, {'text': text, 'thread_id': thread, 'turn_uuid': str(uuid.uuid4()),
                                     **({'attachment_refs': refs} if refs else {})}, started)
            got.update(id=row['id'], group=row['group'], n=n, text=text, expect=row.get('expect', ''),
                       rub=str(self._settle(before)), rounds=self._rounds)
            out.append(got)
            if self.stopped:
                break
        return out

    @staticmethod
    def _upload(client, thread, path):
        with open(path, 'rb') as fh:
            data = client.post('/catalog/api/assistant/files/', {'thread_id': thread, 'file': fh}).json()
        return data['files'][0]['id']

    def _say(self, client, body, started):
        r = client.post('/catalog/api/assistant/stream/', json.dumps(body), content_type='application/json')
        if not getattr(r, 'streaming', False):
            return {'status': r.status_code, 'reply': '', 'error': 'http_%d' % r.status_code, 'names': []}
        first = {}
        names, last, buf = [], {}, ''
        for piece in r.streaming_content:
            buf += piece.decode('utf-8')
            while '\n\n' in buf:
                block, buf = buf.split('\n\n', 1)
                lines = dict(x.split(': ', 1) for x in block.split('\n') if ': ' in x and not x.startswith(':'))
                name = lines.get('event')
                if not name:
                    continue
                data = json.loads(lines['data'])
                if name == 'retract' and not data.get('text'):
                    first.pop('delta', None)     # забранный целиком текст ответом не считаем, оставленное начало считаем
                first.setdefault(name, round(time.monotonic() - started, 2))
                if name == 'status':
                    names.append(data.get('text', ''))
                last = data if name in ('done', 'error') else last
        from problems.models_platform import ChatTurn

        turn = ChatTurn.objects.filter(client_uuid=body['turn_uuid']).first()
        env = turn.envelope if turn else {}
        return {'status': 200, 'reply': last.get('reply', ''), 'error': last.get('error', ''), 'mode': last.get('mode', ''),
                'used': env.get('used') or [], 'names': names, 'sources': [s['url'] for s in last.get('sources') or []],
                'tasks': [t['problem_id'] for t in last.get('tasks') or []], 'choices': last.get('choices'),
                'cut': bool(last.get('stopped') or agent.BROKEN_NOTE in (last.get('notes') or [])),
                'first_status': first.get('status'), 'first_text': first.get('delta'),
                'seconds': round(time.monotonic() - started, 2)}

    # ── Отчёт ─────────────────────────────────────────────────────────

    @staticmethod
    def _ok(group, turns):
        """Грубая проверка разговора. None — судить только глазами."""
        if any(t['error'] for t in turns):
            return False
        used = {u for t in turns for u in t['used']}
        if group == 'web_yes':
            return bool(used & {'web_search', 'web_read'}) and any(t['sources'] for t in turns)
        if group == 'web_no':
            return not used & {'web_search', 'web_read'}
        if group == 'tour_yes':
            return all(t['mode'] in ('tour', 'tour_ask') for t in turns)
        if group == 'tour_no':
            return not any(t['mode'] in ('tour', 'tour_ask') for t in turns)
        return None

    def _write(self, folder, done, o):
        by = {}
        for t in done:
            by.setdefault(t['id'], []).append(t)
        groups = {}
        for turns in by.values():
            ok = self._ok(turns[0]['group'], turns)
            if ok is not None:
                cell = groups.setdefault(turns[0]['group'], {'ok': 0, 'of': 0})
                cell['of'] += 1
                cell['ok'] += int(ok)
        paid = sorted(float(t['rub']) for t in done if Decimal(t['rub']) > 0)
        text = sorted(t['first_text'] for t in done if t.get('first_text') is not None and t.get('used') is not None)
        full = [t['seconds'] for t in done if t.get('first_text') is not None and t.get('used') is not None and t.get('seconds') is not None]
        sha, dirty = sha_of(str(settings.BASE_DIR))
        summary = {
            'live': self.live, 'approval': o['approval'], 'sha': sha, 'dirty': dirty, 'stopped': self.stopped,
            'provider': o['provider'] if self.live else 'fake',
            'model': settings.ASSISTANT_AGENT_MODEL if self.live else 'fake', 'effort': getattr(settings, 'ASSISTANT_EFFORT', 'high'),
            'web': self.live and not o['no_web'], 'talks': len(by), 'turns': len(done),
            'groups': groups, 'spent_rub': str(sum((Decimal(t['rub']) for t in done), Decimal('0'))),
            'ledger_rub': str(self.ledger.spent()), 'errors': sum(1 for t in done if t['error']),
            'cut': sum(1 for t in done if t.get('cut')),
            'rub_median': statistics.median(paid) if paid else None,
            'rub_p95': paid[min(len(paid) - 1, int(len(paid) * 0.95))] if paid else None,
            'first_text_median': statistics.median(text) if text else None,
            'full_median': statistics.median(full) if full else None,
            'first_status_max': max((t['first_status'] for t in done if t.get('first_status') is not None), default=None)}
        with open(os.path.join(folder, 'summary.json'), 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=1)
        with open(os.path.join(folder, 'answers.jsonl'), 'w', encoding='utf-8') as fh:
            fh.writelines(json.dumps(t, ensure_ascii=False) + '\n' for t in done)
        with open(os.path.join(folder, 'read.md'), 'w', encoding='utf-8') as fh:
            for key, turns in by.items():
                fh.write('\n## %s, %s\nЖдём: %s\n' % (key, turns[0]['group'], turns[0]['expect']))
                for t in turns:
                    fh.write('\n**%s**\n\n%s\n\n_инструменты: %s; карточки: %s; источники: %s; %s ₽, %s с_\n' % (
                        t['text'], t['reply'] or t['error'], ', '.join(t.get('used') or []) or 'нет',
                        t.get('tasks') or 'нет', ', '.join(t.get('sources') or []) or 'нет', t['rub'], t.get('seconds')))
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
