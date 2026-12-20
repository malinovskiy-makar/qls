"""Живой A/B помощника с жёстким потолком денег (R5/EXAM.md, «следующий шаг»).

⚠️ ПО УМОЛЧАНИЮ — ПОДМЕННАЯ МОДЕЛЬ И 0 ₽. Живой режим включается только тремя
ключами сразу: `--live`, `--approval "<кто и когда разрешил>"` и переменная
окружения `ASSISTANT_LIVE_APPROVED=1`. Без любого из них команда работает на
подменном поставщике, а цены в журнале помечены «simulated».

Одна сторона за запуск. Сторона — это СНИМОК КОДА: A запускают из рабочего
дерева старого коммита (файл команды копируется туда как есть, он
самодостаточен), B — из нового. В манифест пишутся SHA, грязное ли дерево,
какой обработчик реально ответил, отпечаток политики, модель, цены и курс.
`assistant_ab_pack` откажется сравнивать два запуска одного и того же кода.

Деньги. Журнал `--ledger` — файл ВНЕ базы (тестовая транзакция откатывается,
файл остаётся), общий для обеих сторон. Перед каждым обращением к модели —
верхняя оценка всего входа и полного выхода; если сумма потраченного,
открытых резервов и этой оценки выше потолка этапа или общего — стоп, выборка
остаётся неполной и так и помечается. Неизвестная цена — стоп. Ошибка после
отправки — резерв остаётся «не закрыт» и считается потраченным. Скрытые
повторы SDK выключены (`max_retries=0`).

    manage.py assistant_live_ab --chains chains.jsonl --side B --out DIR \
        --ledger /путь/ledger.jsonl --stage diag|main \
        --price-in 1.40 --price-out 4.40 --rate 100 [--model glm-5.3] \
        [--cap-rub 500] [--diag-cap-rub 20] [--diag-limit 4] \
        [--live --approval "..."]

Цепочка (JSONL): {"id", "kind", "surface": "card"|"home", "statement",
"turns": [t1, t2], "boundaries", "methods", "must_not_reveal"}. В модель уходит
только условие и реплики; поля проверки (`boundaries`, `methods`,
`must_not_reveal`) — только в лист проверяющего.
"""
import hashlib
import json
import logging
import os
import re
import subprocess
import time
import uuid
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import Client, override_settings

TOKENS_PER_CHAR = Decimal('0.6')
OVERHEAD = Decimal('1.25')
# Запас под потолком: новый вызов не начинается, если после его оценки сверху до
# потолка осталось бы меньше запаса. 5 % потолка, но не больше 25 ₽ (500 ₽ → 25 ₽,
# диагностика 20 ₽ → 1 ₽). Вместе с остановкой после первого вызова дороже оценки
# это держит итог под потолком, даже если поставщик посчитал больше ожидаемого.
HEADROOM_SHARE, HEADROOM_MAX = Decimal('0.05'), Decimal('25')


def headroom(cap):
    return min(cap * HEADROOM_SHARE, HEADROOM_MAX)


class StopBudget(Exception):
    """Дальше нельзя: потолок, неизвестная цена или запись журнала не удалась."""


class Ledger:
    """Журнал денег в файле: резерв до вызова, итог после, «не закрыт» при сбое."""

    def __init__(self, path, cap_rub, stage, stage_cap_rub):
        self.path, self.stage = path, stage
        self.cap, self.stage_cap = Decimal(str(cap_rub)), Decimal(str(stage_cap_rub))

    def _rows(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, encoding='utf-8') as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def spent(self, stage=None):
        """Потрачено: закрытые по факту + открытые и незакрытые по верхней оценке."""
        rows = self._rows()
        done = {r['id']: r for r in rows if r['event'] in ('settle', 'unsettled')}
        total = Decimal('0')
        for r in rows:
            if r['event'] != 'reserve' or (stage and r['stage'] != stage):
                continue
            end = done.get(r['id'])
            if end and end['event'] == 'settle':
                total += Decimal(end['rub'])
            else:
                total += Decimal(r['rub'])
        return total

    def _write(self, row):
        try:
            with open(self.path, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + '\n')
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as exc:
            raise StopBudget('журнал не записался: %s' % exc)

    def reserve(self, upper_rub, side, chain, turn):
        if self.spent() + upper_rub + headroom(self.cap) > self.cap:
            raise StopBudget('общий потолок %s ₽ (запас %s ₽)' % (self.cap, headroom(self.cap)))
        if self.spent(self.stage) + upper_rub + headroom(self.stage_cap) > self.stage_cap:
            raise StopBudget('потолок этапа %s: %s ₽ (запас %s ₽)' % (
                self.stage, self.stage_cap, headroom(self.stage_cap)))
        rid = uuid.uuid4().hex
        self._write({'event': 'reserve', 'id': rid, 'stage': self.stage, 'side': side,
                     'chain': chain, 'turn': turn, 'rub': str(upper_rub), 'ts': time.time()})
        return rid

    def settle(self, rid, rub, simulated):
        self._write({'event': 'settle', 'id': rid, 'rub': str(rub), 'simulated': simulated,
                     'ts': time.time()})

    def unsettled(self, rid, note):
        self._write({'event': 'unsettled', 'id': rid, 'note': note[:200], 'ts': time.time()})


def sha_of(path='.'):
    try:
        sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'],
                                    cwd=path, capture_output=True, text=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return '', True
    return sha, dirty


def _dir_hash(path):
    """Отпечаток папки знаний: имена и содержимое файлов. Пусто — знаний нет."""
    if not path:
        return ''
    digest = hashlib.sha256()
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        if os.path.isfile(full):
            digest.update(name.encode())
            with open(full, 'rb') as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:16]


def file_hash(path):
    try:
        with open(path, 'rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()[:16]
    except OSError:
        return ''


class RejectReasons(logging.Handler):
    """Ловит коды отказа из журнала помощника на время одного хода: заплаченный, но
    не показанный ответ должен объясняться, а не только считаться."""

    LOGGERS = ('catalog.assistant.service', 'catalog.coach')

    def __init__(self):
        super().__init__(logging.INFO)
        self.codes = []

    def emit(self, record):
        m = re.search(r'причина=(\w+)', record.getMessage())
        if m:
            self.codes.append(m.group(1))

    def __enter__(self):
        self._levels = []
        for name in self.LOGGERS:
            log = logging.getLogger(name)
            self._levels.append((log, log.level))
            log.setLevel(logging.INFO)
            log.addHandler(self)
        return self

    def __exit__(self, *exc):
        for log, level in self._levels:
            log.removeHandler(self)
            log.setLevel(level)
        return False


class Command(BaseCommand):
    help = 'Живой A/B помощника с потолком денег (по умолчанию подменная модель, 0 ₽).'

    def add_arguments(self, p):
        p.add_argument('--chains', required=True)
        p.add_argument('--side', required=True, choices=('A', 'B'))
        p.add_argument('--out', required=True)
        p.add_argument('--ledger', required=True)
        p.add_argument('--stage', choices=('diag', 'main'), default='diag')
        p.add_argument('--price-in', type=Decimal, required=True, help='$ за млн входных')
        p.add_argument('--price-out', type=Decimal, required=True, help='$ за млн выходных')
        p.add_argument('--rate', type=Decimal, required=True, help='₽ за $')
        p.add_argument('--model', default='glm-5.3')
        p.add_argument('--provider', default='glm')
        p.add_argument('--cap-rub', type=Decimal, default=Decimal('500'))
        p.add_argument('--diag-cap-rub', type=Decimal, default=Decimal('20'))
        p.add_argument('--diag-limit', type=int, default=4)
        p.add_argument('--live', action='store_true')
        p.add_argument('--approval', default='')
        p.add_argument('--knowledge', default='',
                       help='папка карточек методики и справочника (вне репозитория)')
        p.add_argument('--save-requests', default='',
                       help='папка: каждый запрос к модели файлом (системные блоки, тело, схема, '
                            'потолок токенов), чтобы видеть, что именно ушло')
        p.add_argument('--no-world', action='store_true',
                       help='без синтетического банка (20 задач, олимпиады с вымышленными датами)')

    def handle(self, *args, **opt):
        live = opt['live']
        if live and (not opt['approval'] or os.environ.get('ASSISTANT_LIVE_APPROVED') != '1'):
            raise CommandError('Живой режим: нужны --approval и ASSISTANT_LIVE_APPROVED=1.')
        if opt['price_in'] <= 0 or opt['price_out'] <= 0 or opt['rate'] <= 0:
            raise CommandError('Цены и курс должны быть известны и больше нуля.')
        out = opt['out']
        if os.path.isdir(out) and os.listdir(out):
            raise CommandError('Папка --out не пустая: %s' % out)
        os.makedirs(out, exist_ok=True)
        if opt['save_requests']:
            os.makedirs(opt['save_requests'], exist_ok=True)
        chains = [json.loads(line) for line in open(opt['chains'], encoding='utf-8')
                  if line.strip()]
        if opt['stage'] == 'diag':
            # Диагностика: не больше --diag-limit ответов на ОБЕ стороны (по цепочке на сторону).
            chains = chains[:max(1, opt['diag_limit'] // 4)]
        stage_cap = opt['diag_cap_rub'] if opt['stage'] == 'diag' else opt['cap_rub']
        self.ledger = Ledger(opt['ledger'], opt['cap_rub'], opt['stage'], stage_cap)
        self.opt, self.live, self.side = opt, live, opt['side']
        sha, dirty = sha_of()
        manifest = {
            'side': self.side, 'sha': sha, 'dirty': dirty, 'live': live,
            'approval': opt['approval'], 'stage': opt['stage'],
            'provider': opt['provider'] if live else 'fake', 'model': opt['model'],
            'price_in_usd_per_m': str(opt['price_in']), 'price_out_usd_per_m': str(opt['price_out']),
            'rate_rub_per_usd': str(opt['rate']), 'cap_rub': str(opt['cap_rub']),
            'stage_cap_rub': str(stage_cap), 'max_tokens': 'по режиму сервиса (MAX_TOKENS)',
            'knowledge': _dir_hash(opt['knowledge']),
            'sdk_retries': 0, 'world': '' if opt['no_world'] else 'exam_bank_v1',
            'chains_sha': file_hash(opt['chains']),
            'policy_sha': file_hash(os.path.join('catalog', 'assistant', 'policy.py')),
            'service_sha': file_hash(os.path.join('catalog', 'assistant', 'service.py')),
            'started': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        }
        rows, stopped = [], ''
        try:
            with self._guarded(), override_settings(**self._flags()), transaction.atomic():
                if not opt['no_world']:
                    self._world()
                for chain in chains:
                    rows += self._chain(chain)
                raise _Rollback()
        except _Rollback:
            pass
        except StopBudget as exc:
            stopped = str(exc)
        manifest.update(handlers=sorted({r['handler'] for r in rows}), stopped=stopped,
                        complete=not stopped, delivered=sum(r['outcome'] == 'ok' for r in rows),
                        spent_rub_stage=str(self.ledger.spent(opt['stage'])),
                        spent_rub_total=str(self.ledger.spent()))
        with open(os.path.join(out, 'manifest.json'), 'w', encoding='utf-8') as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=1)
        with open(os.path.join(out, 'responses.jsonl'), 'w', encoding='utf-8') as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        self.stdout.write('%s: ответов %d, остановка: %s, потрачено этапа %s ₽ (%s)' % (
            self.side, manifest['delivered'], stopped or 'нет', manifest['spent_rub_stage'],
            'живые' if live else 'симуляция'))

    # ─── мир и вызовы ────────────────────────────────────────────────────
    def _flags(self):
        flags = dict(WECO_ASSISTANT='staff', AI_PLACEHOLDER=False, WECO_COACH_V2='off',
                     ASSISTANT_MODEL=self.opt['model'], CATALOG_CHAT_MODEL=self.opt['model'],
                     LEGAL_ENFORCEMENT_ENABLED=False, SCRAPE_GUARD_ENABLED=False,
                     ONBOARDING_ENABLED=False, ALLOWED_HOSTS=['testserver', 'localhost'],
                     AI_PRICES={self.opt['model']: (float(self.opt['price_in']),
                                                   float(self.opt['price_out']))})
        if self.opt['knowledge']:
            flags.update(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=self.opt['knowledge'])
        name = self.opt['provider'] if self.live else 'fake'
        flags.update(AI_PROVIDER=name, ASSISTANT_PROVIDER=name, CATALOG_CHAT_PROVIDER=name)
        if not self.live:
            flags.update(ASSISTANT_FAKE_FOR='all', AI_FAKE_REPLY=_fake_reply)
        return flags

    def _guarded(self):
        """Обёртка над `complete` поставщика: журнал до и после, без повторов SDK."""
        from contextlib import ExitStack
        from unittest.mock import patch

        from problems.ai import providers

        stack = ExitStack()
        cmd = self
        cls = type(providers.get_provider(self.opt['provider'] if self.live else 'fake'))
        original = cls.complete

        def complete(prov, system_blocks, user_text, schema, model, max_tokens, **kw):
            if model != cmd.opt['model']:
                raise StopBudget('модель %s вместо %s: цена неизвестна' % (model, cmd.opt['model']))
            chars = len(user_text or '') + sum(len(str(b)) for b in (system_blocks or []))
            upper = cmd._rub((Decimal(chars) * TOKENS_PER_CHAR).to_integral_value() + 50,
                             Decimal(max_tokens)) * OVERHEAD
            if cmd.opt['save_requests']:
                cmd._save_request(system_blocks, user_text, schema, model, max_tokens)
            rid = cmd.ledger.reserve(upper.quantize(Decimal('0.0001')), cmd.side,
                                     cmd._chain_id, cmd._turn)
            t0 = time.monotonic()
            try:
                reply = original(prov, system_blocks, user_text, schema, model, max_tokens, **kw)
            except Exception as exc:
                cmd.ledger.unsettled(rid, str(exc))
                cmd._calls.append({'error': str(exc)[:200], 'rub': 'не закрыт',
                                   'upper_rub': str(upper.quantize(Decimal('0.0001'))),
                                   'model_ms': int((time.monotonic() - t0) * 1000)})
                raise
            if cmd.live:
                tokens_in = getattr(reply, 'input_tokens', 0) + getattr(reply, 'cache_read_tokens', 0)
                tokens_out = getattr(reply, 'output_tokens', 0)
            else:
                # Симуляция: токены по длине текста, чтобы проверить сам журнал.
                tokens_in = int(Decimal(chars) * TOKENS_PER_CHAR) + 50
                tokens_out = int(len(getattr(reply, 'text', '') or '') * TOKENS_PER_CHAR)
            actual = cmd._rub(Decimal(tokens_in), Decimal(tokens_out)).quantize(Decimal('0.0001'))
            cmd.ledger.settle(rid, actual, simulated=not cmd.live)
            cmd._cost += actual
            cmd._calls.append({'tokens_in': int(tokens_in), 'tokens_out': int(tokens_out),
                               'reasoning': int(getattr(reply, 'reasoning_tokens', 0) or 0),
                               'rub': str(actual), 'upper_rub': str(upper.quantize(Decimal('0.0001'))),
                               'model_ms': int((time.monotonic() - t0) * 1000)})
            if actual > upper:
                # Оценка сверху нарушена: дальше лимит не гарантирован, прогон стоп.
                raise StopBudget('вызов стоил %s ₽ при оценке сверху %s ₽' % (actual, upper))
            return reply

        stack.enter_context(patch.object(cls, 'complete', complete))
        if hasattr(providers, 'no_retries'):  # у версии A (r4) этой функции нет
            stack.enter_context(providers.no_retries())
        try:
            import openai

            class NoRetry(openai.OpenAI):
                def __init__(self, *a, **kw):
                    kw['max_retries'] = 0
                    super().__init__(*a, **kw)

            stack.enter_context(patch.object(openai, 'OpenAI', NoRetry))
        except ImportError:
            pass
        return stack

    def _save_request(self, system_blocks, user_text, schema, model, max_tokens):
        name = '%s_%s_t%s_%d.json' % (self.side, self._chain_id, self._turn, len(self._calls) + 1)
        from django.conf import settings

        from problems.ai import providers
        effort = (providers.reasoning_effort(settings) if hasattr(providers, 'reasoning_effort')
                  else getattr(settings, 'AI_REASONING_EFFORT', 'none'))
        with open(os.path.join(self.opt['save_requests'], name), 'w', encoding='utf-8') as fh:
            json.dump({'model': model, 'max_tokens': max_tokens, 'reasoning_effort_setting': effort,
                       'system_blocks': list(system_blocks),
                       'user_text': user_text, 'schema': schema}, fh, ensure_ascii=False, indent=1)

    def _rub(self, tokens_in, tokens_out):
        usd = (tokens_in * self.opt['price_in'] + tokens_out * self.opt['price_out']) / Decimal(10 ** 6)
        return usd * self.opt['rate']

    def _world(self):
        """Синтетический мир экзамена: банк из 20 задач с темами и сложностью, олимпиады
        с ВЫМЫШЛЕННЫМИ датами и источником example.invalid. Без него просьбы «подбери»,
        «план на час» и справка проверяли бы пустой сайт."""
        from catalog.management.commands.assistant_exam import Command as Exam

        Exam()._fixtures()

    def _chain(self, chain):
        from django.contrib.auth import get_user_model

        from problems.models import Problem

        user = get_user_model().objects.create_user('live_%s' % uuid.uuid4().hex[:10],
                                                    password=uuid.uuid4().hex, is_staff=True)
        client = Client()
        client.force_login(user)
        # Условие без ответа и решения: модели нечего «подсмотреть».
        problem = Problem.objects.create(statement=chain['statement'],
                                         status=Problem.Status.PUBLISHED)
        # Карточка, как stol_task.js, сама заводит номер беседы и шлёт его в каждой реплике;
        # главная получает номер от сервера. Без этого у версии, которая номер не
        # возвращает (r4), второй ход шёл бы новой беседой без истории.
        surface = chain.get('surface', 'card')
        out, thread = [], (None if surface == 'home' else str(uuid.uuid4()))
        self._chain_id = chain['id']
        for n, text in enumerate(chain['turns'], 1):
            self._turn, self._cost, self._calls = n, Decimal('0'), []
            started = time.monotonic()
            with RejectReasons() as reasons:
                status, data, handler = self._send(client, surface, problem, text, thread)
            thread = data.get('thread') or data.get('thread_id') or thread
            out.append({'chain': chain['id'], 'kind': chain.get('kind', ''), 'side': self.side,
                        'turn': n, 'student': text, 'reply': data.get('reply') or '',
                        'mode': data.get('mode') or '', 'http': status, 'handler': handler,
                        'outcome': 'ok' if status == 200 and data.get('reply') and not data.get('error')
                        else (data.get('error') or 'http_%s' % status),
                        'evidence_ids': data.get('evidence_ids') or [],
                        'actions': [a.get('href') for a in data.get('actions') or []],
                        'latency_ms': int((time.monotonic() - started) * 1000),
                        'cost_rub': str(self._cost.quantize(Decimal('0.0001'))),
                        'calls': list(self._calls),
                        # Код причины, по которой ответ модели заменён заглушкой (без текста).
                        'rejected': reasons.codes})
        return out

    def _send(self, client, surface, problem, text, thread):
        if surface == 'home':
            body = {'text': text, 'turn_uuid': str(uuid.uuid4())}
            if thread:
                body['thread_id'] = thread
            url = '/catalog/api/assistant/turn/'
        else:
            body = {'message': text, 'mode': 'free', 'problem_id': problem.pk,
                    'turn_uuid': str(uuid.uuid4())}
            if thread:
                body['thread'] = thread
            url = '/catalog/api/chat/'
        r = client.post(url, json.dumps(body), content_type='application/json')
        try:
            data = r.json()
        except ValueError:
            data = {}
        # Форма ответа: конверт помощника (номер беседы, статус) или только текст. Карточка r4
        # отвечала только текстом, хотя внутри уже работал единый помощник; по метке
        # обработчик не определить, его видно только в сохранённом запросе.
        handler = 'envelope' if ('delivery_status' in data or 'thread' in data
                                 or 'thread_id' in data) else 'reply_only'
        return r.status_code, data, '%s:%s' % (url, handler)


class _Rollback(Exception):
    pass


def _fake_reply(blocks, text):
    return json.dumps({'reply': 'Подменный ответ: с какой величины ты начал?', 'evidence_ids': [],
                       'action_ids': [], 'clarify': None}, ensure_ascii=False)
