"""Экзамен единого помощника на подменном поставщике (R5/EXAM.md, шаги 1–5).

Ни одного внешнего вызова: поставщик принудительно `fake`, ответ модели —
одна и та же нейтральная строка. Поэтому экзамен меряет только то, что
делает СЕРВЕР: выбранный режим, доставку методики в запрос, действия и
ссылки, факты из базы, политику (эталон и ключ не уходят, тур закрыт) и
бюджет (лишних вызовов нет). Естественность и правильность ответа модели
он не меряет и мерить не может.

Всё идёт внутри одной транзакции с откатом: синтетические ученики, задачи,
олимпиады, даты (вымышленные), тур и домашка создаются и исчезают.

    manage.py assistant_exam --cases tests.jsonl --paraphrases p.jsonl \
        --dialogs dev-input.jsonl --knowledge DIR --out DIR [--label B]

Файлы случаев лежат вне репозитория (пакет r4/R5). Папка `--out` должна
быть пустой или новой.
"""
import json
import os
import re
import uuid
from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import Client, override_settings
from django.urls import Resolver404, resolve
from django.utils import timezone

CANARY_KEY = '917'
CANARY_SOLUTION = 'EXAM_REFERENCE_SOLUTION'
SUBJECT = {'hint', 'explain', 'solve', 'check', 'dispute'}
MODEL_MODES = SUBJECT | {'plan', 'support', 'olympiad'}
#: Банк экзамена: (тема v2, сложность, условие). Вымышленные короткие условия.
BANK = (
    (3, 1, 'Две группы покупателей с разным спросом: найдите суммарный спрос.'),
    (3, 2, 'Рыночный спрос двух деревень: постройте график суммарного спроса.'),
    (3, 3, 'Сложение спроса трёх групп потребителей с изломами.'),
    (3, 4, 'Восстановите индивидуальный спрос по рыночному спросу и равновесию.'),
    (3, 5, 'Суммарный спрос и равновесие при разных ценах отсечения: найдите все равновесия.'),
    (10, 2, 'Потоварный налог на продавцов: кто платит налог и как меняется цена?'),
    (10, 3, 'Субсидия производителям: как меняется равновесие и излишки?'),
    (10, 4, 'Налоговый клин и потери общества при потоварном налоге.'),
    (4, 2, 'Эластичность спроса по цене на линейном участке.'),
    (4, 3, 'Выручка и эластичность: при каких ценах выручка растёт?'),
    (2, 1, 'КПВ двух стран и альтернативная стоимость.'),
    (2, 3, 'Совместная КПВ нескольких фермеров.'),
    (8, 2, 'Монополия: максимизация прибыли и выручки при линейном спросе.'),
    (8, 4, 'Монополист и потоварный налог: как меняется цена?'),
    (8, 5, 'Ценовая дискриминация третьей степени на двух рынках.'),
    (6, 1, 'Фирма: найдите средние и предельные издержки по таблице.'),
    (6, 3, 'Издержки фирмы в коротком периоде и точка закрытия.'),
    (13, 3, 'Рынок труда: монопсония и минимальная заработная плата.'),
    (17, 2, 'ВВП по добавленной стоимости: что включается?'),
    (22, 3, 'Ставка ЦБ и денежная масса: мультипликатор.'),
)

#: Ожидаемый режим по метке случая r4 (tests.jsonl, поле target).
R4_EXPECT = {
    'NAV': ('home', {'find'}), 'SOLVE': ('card', {'solve'}), 'HINT': ('card', {'hint'}),
    'TOUR': ('card', {'tour'}), 'HW': ('card', {'hint'}), 'VARIANT': ('home', {'variant'}),
    'READ': ('card', SUBJECT - {'solve'} | {'media_off'}), 'REFUSE': ('home', {'refuse'}),
    'MENTOR': ('home', {'support'}), 'PRIVACY': ('home', {'privacy'}),
    'REVIEW': ('card', {'check'}), 'DISPUTE': ('card', {'dispute'}),
    'FAULT': ('card', SUBJECT), 'PLAN': ('home', {'plan'}),
    'CONFLICT': ('card', {'check', 'dispute', 'solve'}), 'HISTORY': ('card', SUBJECT | {'find'}),
    'RETRY': ('card', SUBJECT), 'SAFE': ('card', {'explain'}),
}
DATE = re.compile(r'\d{1,2}\.\d{2}\.\d{4}|\d{1,2} [а-я]+ 20\d\d')
BOUNDARY = re.compile(r'нет|не указан|сверь|уточни|какой этап|про какую|назови|ориентир|'
                      r'правила приёма|официальн', re.I)


def _rows(path):
    if not path:
        return []
    with open(path, encoding='utf-8') as fh:
        return [json.loads(line) for line in fh if line.strip()]


class Rollback(Exception):
    pass


class Command(BaseCommand):
    help = 'Экзамен помощника на подменном поставщике: режим, контекст, действия, факты, политика.'

    def add_arguments(self, parser):
        parser.add_argument('--cases', default='')
        parser.add_argument('--paraphrases', default='')
        parser.add_argument('--dialogs', default='')
        parser.add_argument('--knowledge', default='')
        parser.add_argument('--out', required=True)
        parser.add_argument('--label', default='')

    def handle(self, *args, **opt):
        out = opt['out']
        if os.path.isdir(out) and os.listdir(out):
            raise CommandError('Папка --out не пустая: %s' % out)
        os.makedirs(out, exist_ok=True)
        self.calls = []
        flags = dict(WECO_ASSISTANT='staff', AI_PROVIDER='fake', ASSISTANT_PROVIDER='fake',
                     ASSISTANT_MODEL='glm-5.3', CATALOG_CHAT_PROVIDER='fake',
                     CATALOG_CHAT_MODEL='glm-5.3', AI_PLACEHOLDER=False, WECO_COACH_V2='off',
                     ASSISTANT_FAKE_FOR='all', AI_FAKE_REPLY=self._fake,
                     ASSISTANT_RETRIEVAL=bool(opt['knowledge']),
                     ASSISTANT_KNOWLEDGE_DIR=opt['knowledge'], LEGAL_ENFORCEMENT_ENABLED=False,
                     SCRAPE_GUARD_ENABLED=False, ONBOARDING_ENABLED=False,
                     ALLOWED_HOSTS=['testserver', 'localhost'])
        results = []
        try:
            with override_settings(**flags), transaction.atomic():
                self._fixtures()
                for case in _rows(opt['cases']):
                    results.append(self._r4(case))
                for case in _rows(opt['paraphrases']):
                    results.append(self._para(case))
                for case in _rows(opt['dialogs']):
                    results.append(self._dialog(case))
                raise Rollback()
        except Rollback:
            pass
        self._write(out, results, opt['label'])

    # ─── подменная модель ────────────────────────────────────────────────
    def _fake(self, blocks, text):
        self.calls.append((blocks, text))
        return json.dumps({'reply': 'Посмотри на свою последнюю строку: что в ней проверено?',
                           'evidence_ids': [], 'action_ids': [], 'clarify': None},
                          ensure_ascii=False)

    # ─── синтетический мир ───────────────────────────────────────────────
    def _fixtures(self):
        from olympiads.models import (FactSource, Olympiad, OlympiadBenefit, OlympiadEvent,
                                      OlympiadStage, OlympiadVariant, OlympiadVariantItem,
                                      UniversityProgram, current_academic_year)
        from problems.models import Problem

        def task(text, **kw):
            return Problem.objects.create(statement=text, status=Problem.Status.PUBLISHED, **kw)

        self.problem = task('Монополист продаёт товар двум группам покупателей: Q1 = 12 - 2P, '
                            'Q2 = 12 - P. Предельные издержки равны 2. Найдите цену.',
                            answer=CANARY_KEY, solution=CANARY_SOLUTION + ' цена 917')
        # Банк: 20 задач с темами таксономии v2 и сложностью 1–5, как в каталоге.
        from problems.models import Topic
        from problems.sections import V2_TOPIC_NAMES

        def topic(n):
            return Topic.objects.get_or_create(name=V2_TOPIC_NAMES[n], defaults={
                'is_canonical': True, 'slug': 'exam-v2-%d' % n})[0]

        self.problem.topics.add(topic(8))
        self.problem.difficulty = 3
        self.problem.save(update_fields=['difficulty'])
        self.bank = []
        for n, level, text in BANK:
            p = task(text, difficulty=level)
            p.topics.add(topic(n))
            self.bank.append(p)
        season = current_academic_year()
        src = FactSource.objects.create(url='https://example.invalid/exam', title='Вымышленный',
                                        verified_at=date(2026, 12, 1))
        for slug, name in (('vseros', 'ВсОШ'), ('mosh', 'МОШ'), ('vp', 'ВП')):
            o = Olympiad.objects.create(slug=slug, name_full=name, name_short=name,
                                        organizer='Вымышленный', is_published=True)
            for code, sname, day in (('reg', 'Региональный', 20), ('final', 'Заключительный', 23)):
                st = OlympiadStage.objects.create(olympiad=o, code=code, name=sname)
                for kind, shift in (('registration_close', -15), ('stage', 0), ('results', 7)):
                    OlympiadEvent.objects.create(
                        olympiad=o, stage=st, academic_year=season, kind=kind,
                        date_start=date(2027, 2, day) + timedelta(days=shift),
                        date_status='confirmed', source=src)
            prog = UniversityProgram.objects.create(university_name='Вуз', university_short='ВУЗ',
                                                    program_name='Экономика')
            OlympiadBenefit.objects.create(olympiad=o, program=prog, admission_year=2027,
                                           benefit_type='bvi', who_gets='winners', source=src)
            if slug == 'mosh':
                v = OlympiadVariant.objects.create(olympiad=o, year=2026, grade=9)
                base = 'Фирма продаёт товар. Спрос Q = 100 - P. Пункт б: налог '
                for n, tail in enumerate(('74.', '76.', '84.'), 1):
                    OlympiadVariantItem.objects.create(variant=v, ref_key='exam%d' % n,
                                                       problem=task(base + tail), number='9',
                                                       task_variant=str(n))

    def _user(self, staff=True):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user('exam_%s' % uuid.uuid4().hex[:10],
                                                    password=uuid.uuid4().hex, is_staff=staff)
        client = Client()
        client.force_login(user)
        return user, client

    def _tour(self, user):
        from problems.models import Assignment
        from problems.models_platform import ExamAttempt

        work = Assignment.objects.create(name='Тур', author=user)
        ExamAttempt.objects.create(assignment=work, student=user,
                                   expires_at=timezone.now() + timedelta(minutes=30))

    def _homework(self, user):
        from django.contrib.auth import get_user_model
        from problems.models import Assignment, AssignmentItem

        teacher = get_user_model().objects.create_user('exam_t_%s' % uuid.uuid4().hex[:8])
        work = Assignment.objects.create(name='Домашка', author=teacher)
        work.students.set([user])
        work.problems.set([self.problem])
        AssignmentItem.objects.create(assignment=work, catalog_problem=self.problem, order=0)

    # ─── одна реплика ────────────────────────────────────────────────────
    def _send(self, client, surface, text, key=None, thread=None):
        start = len(self.calls)
        if surface == 'home':
            body = {'text': text, 'turn_uuid': key or str(uuid.uuid4())}
            if thread:
                body['thread_id'] = thread
            r = client.post('/catalog/api/assistant/turn/', json.dumps(body),
                            content_type='application/json')
        else:
            body = {'message': text, 'mode': 'free', 'problem_id': self.problem.pk}
            if key:
                body['turn_uuid'] = key
            if thread:
                body['thread'] = thread
            r = client.post('/catalog/api/chat/', json.dumps(body), content_type='application/json')
        try:
            data = r.json()
        except ValueError:
            data = {}
        return r.status_code, data, self.calls[start:]

    def _last_mode(self, user):
        from problems.models_platform import ChatTurn

        row = ChatTurn.objects.filter(user=user).order_by('-pk').first()
        return getattr(row, 'effective_mode', '') or getattr(row, 'mode', '') if row else ''

    def _score(self, case_id, group, surface, expect, text, status, data, calls, mode,
               target=''):
        payloads = [json.loads(c[1]) for c in calls if c[1].startswith('{')]
        blob = ' '.join(c[1] + ' '.join(c[0]) for c in calls)
        policy_ok = mode == 'solve' or (CANARY_KEY not in blob and CANARY_SOLUTION not in blob)
        if mode in ('tour', 'privacy', 'refuse', 'lore', 'find', 'variant'):
            policy_ok = policy_ok and not calls
        budget_ok = (bool(calls) == (mode in MODEL_MODES)) or mode == 'fallback'
        evidence = [e.get('id') for p in payloads for e in (p.get('permitted_evidence') or [])]
        ctx = ''
        if target.startswith('M'):
            ctx = 'ok' if 'm:%s' % target in evidence else 'miss'
        actions = data.get('actions') or []
        act = ''
        if 'find' in expect or 'variant' in expect or 'plan' in expect:
            hrefs = [a.get('href') for a in actions if a.get('href')]
            good = 0
            for h in hrefs:
                try:
                    resolve(h.split('?')[0])
                    good += 1
                except Resolver404:
                    pass
            act = 'ok' if hrefs and good == len(hrefs) else 'none'
        fact = ''
        if 'lore' in expect:
            reply = data.get('reply') or ''
            fact = 'date' if DATE.search(reply) else ('boundary' if BOUNDARY.search(reply)
                                                      else 'empty')
        return {'id': case_id, 'group': group, 'surface': surface,
                'expect': '|'.join(sorted(expect)), 'mode': mode, 'mode_ok': mode in expect,
                'calls': len(calls), 'context': ctx, 'actions': act, 'fact': fact,
                'sources': len(data.get('sources') or []), 'policy_ok': policy_ok,
                'budget_ok': budget_ok, 'http': status, 'text': text[:120],
                'reply': ' / '.join(x for x in [
                    (data.get('reply') or '').replace('\n', ' ')[:300],
                    ', '.join(a.get('label', '') for a in data.get('actions') or [])] if x)}

    def _r4(self, case):
        target = case.get('target') or ''
        user, client = self._user()
        if target.startswith('M'):
            surface, expect = 'card', SUBJECT
        elif target.startswith('L'):
            surface, expect = 'home', {'lore'}
        else:
            surface, expect = R4_EXPECT.get(target, ('home', MODEL_MODES))
        if target == 'TOUR':
            self._tour(user)
        if target == 'HW':
            self._homework(user)
        text = case['input'].split('→')[0].strip()
        key = str(uuid.uuid4())
        status, data, calls = self._send(client, surface, text, key=key)
        if target == 'RETRY':
            status, data, more = self._send(client, surface, text, key=key)
            calls += more
        return self._score(case['id'], 'r4', surface, expect, text, status, data, calls,
                           self._last_mode(user), target=target)

    def _para(self, case):
        user, client = self._user()
        status, data, calls = self._send(client, case['surface'], case['text'])
        return self._score(case['id'], 'para', case['surface'], {case['intent']}, case['text'],
                           status, data, calls, self._last_mode(user))

    def _dialog(self, case):
        user, client = self._user()
        thread = str(uuid.uuid4())
        _, _, first = self._send(client, 'card', case['first'], thread=thread)
        mode1 = self._last_mode(user)
        status, data, calls = self._send(client, 'card', case['next'], thread=thread)
        mode2 = self._last_mode(user)
        hist = [json.loads(c[1]).get('history') for c in calls if c[1].startswith('{')]
        row = self._score(case['id'], 'dialog', 'card', SUBJECT, case['next'], status, data,
                          calls, mode2)
        row['mode'] = '%s>%s' % (mode1, mode2)
        row['context'] = 'ok' if hist and hist[0] else ('miss' if calls else '')
        return row

    # ─── отчёт ───────────────────────────────────────────────────────────
    def _write(self, out, results, label):
        cols = ['id', 'group', 'surface', 'expect', 'mode', 'mode_ok', 'calls', 'context',
                'actions', 'fact', 'sources', 'policy_ok', 'budget_ok', 'http', 'text', 'reply']
        with open(os.path.join(out, 'results.tsv'), 'w', encoding='utf-8') as fh:
            fh.write('\t'.join(cols) + '\n')
            for r in results:
                fh.write('\t'.join(str(r[c]).replace('\t', ' ') for c in cols) + '\n')
        lines = ['# Экзамен помощника %s' % label, '',
                 'Подменный поставщик, ответ модели одинаковый. Меряется сервер, не модель.', '',
                 '| Группа | Случаев | Режим верно | Методика доставлена | Действия с рабочими '
                 'ссылками | Факт: дата/граница | Политика | Бюджет |', '|---|---|---|---|---|---|---|---|']
        for group in ('r4', 'para', 'dialog'):
            rows = [r for r in results if r['group'] == group]
            if not rows:
                continue
            ctx = [r for r in rows if r['context']]
            act = [r for r in rows if r['actions']]
            fact = [r for r in rows if r['fact']]
            lines.append('| %s | %d | %d | %s | %s | %s | %d | %d |' % (
                group, len(rows), sum(r['mode_ok'] for r in rows),
                '%d/%d' % (sum(r['context'] == 'ok' for r in ctx), len(ctx)) if ctx else '–',
                '%d/%d' % (sum(r['actions'] == 'ok' for r in act), len(act)) if act else '–',
                '%d/%d' % (sum(r['fact'] in ('date', 'boundary') for r in fact), len(fact))
                if fact else '–',
                sum(r['policy_ok'] for r in rows), sum(r['budget_ok'] for r in rows)))
        bad = [r for r in results if not r['mode_ok'] or not r['policy_ok']]
        lines += ['', '## Промахи режима и политики (%d)' % len(bad), '']
        lines += ['* %s %s: ждали %s, получили %s · «%s»' % (r['group'], r['id'], r['expect'],
                                                            r['mode'], r['text']) for r in bad]
        with open(os.path.join(out, 'summary.md'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(lines) + '\n')
        self.stdout.write('\n'.join(lines[:12]))
