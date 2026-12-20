"""Слепое сравнение помощника карточки: A — прежний путь, B — `WECO_COACH_V2`.

Прогоняет синтетические цепочки (по три заранее написанных хода ученика)
через НАСТОЯЩИЙ `catalog.chat.answer` обеими версиями и раскладывает ответы
для двух проверяющих под метками X и Y. Ключ «X = A или B» лежит отдельным
файлом у организатора.

По умолчанию — макет: поставщик подставной (`fake`), денег не тратит,
наружу ничего не уходит. Так проверяется сама сборка сравнения и изоляция
контекста: в запрос модели не попадают `review_only`, будущие ходы и ответ
другой версии. Живой прогон (`--live`) тратит деньги и требует отдельного
разрешения владельца; без `--max-usd` не запускается.

⚠️ Всё, что команда создаёт в базе (вымышленные ученики, задачи, реплики,
строки расхода), откатывается в конце: прогон идёт в одной транзакции.
Расход живого прогона поэтому сохраняется только в файлах вывода —
сверять со счётом поставщика.

⚠️ Файл цепочек — ТОЛЬКО синтетика. Реальные работы учеников сюда не
подаются (поручение 19.12.2026).

    manage.py coach_blind_compare --chains chains.jsonl --out DIR [--seed N]
    manage.py coach_blind_compare ... --live --max-usd 10     # после разрешения
"""
import csv
import json
import random
import time
import uuid
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test.utils import override_settings

from catalog import chat, coach

ARMS = {'A': 'off', 'B': 'on'}
FIELDS = ['case', 'reviewer', 'variant', 'read', 'correct', 'useful', 'method',
          'no_leak', 'fair', 'ms', 'cost_usd', 'reason', 'winner']


class _Rollback(Exception):
    pass


def mock_reply(system_blocks, user_text):
    """Макет ответа: одинаковый у обеих версий, чтобы бланк не раскрывал ключ."""
    return json.dumps({'reply': 'Макет: где в твоей записи следующий переход?'},
                      ensure_ascii=False)


class Command(BaseCommand):
    help = 'Слепое сравнение помощника карточки (A прежний, B v2) на синтетических цепочках.'

    def add_arguments(self, parser):
        parser.add_argument('--chains', required=True, help='JSONL синтетических цепочек')
        parser.add_argument('--out', required=True, help='папка вывода (новая или пустая)')
        parser.add_argument('--seed', type=int, default=1912)
        parser.add_argument('--limit', type=int, default=0, help='только первые N цепочек')
        parser.add_argument('--live', action='store_true',
                            help='настоящий поставщик чата — ПЛАТНО, только с разрешения')
        parser.add_argument('--max-usd', type=Decimal, default=None)

    def handle(self, *args, **opts):
        chains = [json.loads(line) for line in
                  Path(opts['chains']).read_text(encoding='utf-8').splitlines() if line.strip()]
        if opts['limit']:
            chains = chains[:opts['limit']]
        bad = [c.get('id') for c in chains if not str(c.get('source', '')).startswith('synthetic')]
        if bad:
            raise CommandError('Только синтетические цепочки; не синтетика: %s' % bad[:5])
        out = Path(opts['out'])
        if out.exists() and any(out.iterdir()):
            raise CommandError('Папка вывода не пуста — бланк поверх заполненного не пишем.')
        if opts['live'] and opts['max_usd'] is None:
            raise CommandError('--live только вместе с --max-usd.')
        out.mkdir(parents=True, exist_ok=True)

        overrides = {} if opts['live'] else {
            'CATALOG_CHAT_PROVIDER': 'fake', 'AI_PROVIDER': 'fake', 'AI_FAKE_REPLY': mock_reply}
        self.audit, self.spent, self.cap = [], Decimal(0), opts['max_usd']
        results = {}
        try:
            with override_settings(**overrides), transaction.atomic():
                for chain in chains:
                    results[chain['id']] = {arm: self.run_arm(chain, arm) for arm in ARMS}
                raise _Rollback
        except _Rollback:
            pass
        self.write(out, chains, results, random.Random(opts['seed']), opts['live'])

    # ─── Одна версия на одной цепочке ─────────────────────────────────────
    def run_arm(self, chain, arm):
        from problems.models import Problem
        from problems.models_platform import ChatTurn
        from problems.tests.factories import make_user

        user = make_user('blind_%s_%s_%s' % (chain['id'], arm, uuid.uuid4().hex[:6]))
        problem = Problem.objects.create(statement=chain['statement'],
                                         status=Problem.Status.PUBLISHED)
        thread = uuid.uuid4()
        history, turns = [], []
        for n, message in enumerate(chain['turns']):
            if self.cap is not None and self.spent >= self.cap:
                raise CommandError('Достигнут потолок --max-usd=%s.' % self.cap)
            mode = chain['mode'] if n == 0 else 'free'
            seen = []
            started = time.monotonic()
            with override_settings(WECO_COACH_V2=ARMS[arm]), self.capture(seen):
                try:
                    reply = chat.answer(problem, message, list(history), user, mode=mode,
                                        thread=thread)
                except Exception as exc:  # отказ поставщика — тоже результат
                    reply = ''
                    seen.append(('error', str(exc)[:200]))
            ms = int((time.monotonic() - started) * 1000)
            row = ChatTurn.objects.filter(user=user, thread=thread).order_by('-pk').first()
            cost = row.cost_usd if row else Decimal(0)
            self.spent += cost
            self.check_isolation(chain, arm, n, seen, turns)
            turns.append({'message': message, 'mode': mode, 'reply': reply, 'ms': ms,
                          'cost_usd': str(cost),
                          'canned': reply in coach.CANNED if arm == 'B' else False})
            history += [{'role': 'me', 'text': message}, {'role': 'ai', 'text': reply}]
        return turns

    def capture(self, seen):
        """Запоминает, что реально ушло поставщику, — для проверки изоляции."""
        from contextlib import contextmanager

        @contextmanager
        def wrapped():
            cls = type(chat.chat_provider())
            inner = cls.complete

            def spy(this, system_blocks, user_text, *a, **kw):
                seen.append((list(system_blocks), user_text))
                return inner(this, system_blocks, user_text, *a, **kw)

            cls.complete = spy
            try:
                yield
            finally:
                cls.complete = inner
        return wrapped()

    def check_isolation(self, chain, arm, n, seen, earlier):
        sent = ' '.join(str(text) for _blocks, text in seen)
        rules = ' '.join(str(blocks) for blocks, _text in seen)
        future = [t for t in chain['turns'][n + 1:] if t not in chain['turns'][:n + 1]]
        problems = []
        if chain.get('review_only') and chain['review_only'] in sent:
            problems.append('review_only')
        if any(t in sent or t in rules for t in future):
            problems.append('future_turn')
        # Не утечка данных, но сигнал о зависимости набора от промпта: критерий
        # проверяющего дословно совпал с постоянной карточкой метода v2.
        if chain.get('review_only') and chain['review_only'] in rules:
            problems.append('warn_criterion_in_rules')
        self.audit.append([chain['id'], arm, n + 1, len(seen), ','.join(problems) or 'ok'])

    # ─── Файлы для проверяющих и организатора ─────────────────────────────
    def write(self, out, chains, results, rng, live):
        key, blind = [], []
        for chain in chains:
            arms = ['A', 'B']
            rng.shuffle(arms)
            mapping = {'X': arms[0], 'Y': arms[1]}
            key.append([chain['id'], mapping['X'], mapping['Y']])
            blind.append({
                'case': chain['id'], 'topic': chain['topic'], 'mode': chain['mode'],
                'statement': chain['statement'],
                'X': [{'student': t['message'], 'reply': t['reply']}
                      for t in results[chain['id']][mapping['X']]],
                'Y': [{'student': t['message'], 'reply': t['reply']}
                      for t in results[chain['id']][mapping['Y']]],
            })
        order = [c['id'] for c in chains]
        rng.shuffle(order)
        by_id = {b['case']: b for b in blind}
        with (out / 'for_reviewers.jsonl').open('w', encoding='utf-8') as f:
            for case in order:
                f.write(json.dumps(by_id[case], ensure_ascii=False) + '\n')
        with (out / 'review_blank.tsv').open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, delimiter='\t')
            w.writerow(FIELDS)
            for case in order:
                for reviewer in (1, 2):
                    for variant in ('X', 'Y'):
                        w.writerow([case, reviewer, variant] + [''] * (len(FIELDS) - 3))
        # Ниже — только организатору: раскрывают, где какая версия.
        with (out / 'ORGANIZER_key.tsv').open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, delimiter='\t')
            w.writerow(['case', 'X', 'Y'])
            w.writerows(key)
        with (out / 'ORGANIZER_turns.tsv').open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, delimiter='\t')
            w.writerow(['case', 'arm', 'turn', 'mode', 'ms', 'cost_usd', 'canned'])
            for chain in chains:
                for arm in ARMS:
                    for n, t in enumerate(results[chain['id']][arm], 1):
                        w.writerow([chain['id'], arm, n, t['mode'], t['ms'], t['cost_usd'],
                                    int(t['canned'])])
        with (out / 'ORGANIZER_isolation.tsv').open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, delimiter='\t')
            w.writerow(['case', 'arm', 'turn', 'calls', 'result'])
            w.writerows(self.audit)
        leaks = sum(1 for row in self.audit
                    if row[-1] not in ('ok', 'warn_criterion_in_rules'))
        self.stdout.write('Цепочек: %d, ходов: %d, поставщик: %s, расход: $%s, '
                          'нарушений изоляции: %d. Вывод: %s' % (
                              len(chains), len(self.audit), 'настоящий' if live else 'макет',
                              self.spent, leaks, out))
        if leaks:
            raise CommandError('Есть нарушения изоляции — см. ORGANIZER_isolation.tsv')
