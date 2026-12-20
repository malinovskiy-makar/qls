"""Единый помощник после ревью R5: новые границы, наблюдаемые снаружи.

Все данные вымышленные, только подменный поставщик. Карточки методики —
синтетические, во временной папке (настоящие лежат вне репозитория).
"""
import json
import os
import tempfile
import threading
import uuid
from datetime import date
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.assistant import evidence, meter, policy, service
from catalog.tests.test_assistant import FLAGS, _Base
from problems.models import AiUsageLog
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem, make_user

CARDS = [
    {'id': 'T01', 'title': 'Склейка спроса', 'signals': 'групп.{0,15}покупател|суммарн',
     'probe': 'Несколько покупателей видят одну цену. При каком P каждый уходит?',
     'method': 'Нанеси цены отсечения на ось P и складывай только положительные Q.',
     'proof': 'Проверь излом.', 'error': 'Сумма прямых на одном участке не доказывает состав.'},
]
LORE = [{'id': 'X01', 'title': 'МОШ. Порядок', 'url': 'https://example.invalid/mosh',
         'claim': 'Смотреть положение текущего года.', 'tags': 'мош отбор финал',
         'checked': '2026-12-20'}]


class _Knowledge:
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        for name, rows in (('methods.jsonl', CARDS), ('lore.jsonl', LORE)):
            with open(os.path.join(self.dir, name), 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows))
        over = override_settings(ASSISTANT_KNOWLEDGE_DIR=self.dir, ASSISTANT_RETRIEVAL=True)
        over.enable()
        self.addCleanup(over.disable)


class DeliveryTests(_Base):
    def test_same_key_other_text_is_conflict(self):
        key = str(uuid.uuid4())
        self.home('Объясни эластичность', turn_uuid=key)
        r = self.home('Объясни налог', turn_uuid=key)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.seen), 1)

    def test_stale_in_progress_ends(self):
        key = uuid.uuid4()
        row = ChatTurn.objects.create(user=self.user, client_uuid=key, user_text='Объясни налог',
                                      mode='free')
        ChatTurn.objects.filter(pk=row.pk).update(
            created_at=timezone.now() - timezone.timedelta(minutes=5))
        r = self.home('Объясни налог', turn_uuid=str(key)).json()
        self.assertEqual(r['delivery_status'], 'failed')
        self.assertEqual(r['reply'], service.STALE_TEXT)
        self.assertEqual(self.seen, [])

    def test_card_repeat_returns_whole_envelope(self):
        key = str(uuid.uuid4())
        one = self.card('Открой %d' % self.problem.pk, turn_uuid=key)
        two = self.card('Открой %d' % self.problem.pk, turn_uuid=key)
        self.assertEqual(two['delivery_status'], 'repeat')
        self.assertEqual(one['actions'], two['actions'])

    def test_replay_after_tour_ends_is_available_again(self):
        from problems.models_platform import ExamAttempt
        from problems.tests.factories import make_assignment

        self.reply = 'Полный разбор, итог 917.'
        key = str(uuid.uuid4())
        self.card('Реши полностью', turn_uuid=key)
        work = make_assignment(make_user('t_tour', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        att = ExamAttempt.objects.create(assignment=work, student=self.user,
                                         expires_at=timezone.now() + timezone.timedelta(minutes=9))
        self.assertEqual(self.card('Реши полностью', turn_uuid=key)['reply'], policy.TOUR_TEXT)
        att.submitted_at = timezone.now()
        att.save()
        self.assertIn('917', self.card('Реши полностью', turn_uuid=key)['reply'])
        self.assertEqual(len(self.seen), 1)

    def test_tour_started_while_model_thinks(self):
        # Первая проверка (до вызова) — тура нет, вторая (перед доставкой) — уже есть.
        with patch.object(service, 'tour_active', side_effect=[False, True]):
            out = self.card('Реши полностью')
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(out['reply'], policy.TOUR_TEXT)


class ConversationTests(_Base):
    def test_home_thread_continues_in_card(self):
        from catalog.assistant import context

        thread = str(uuid.uuid4())
        token = context.issue(self.user, self.problem)['context_token']
        self.home('У меня q1 = 400 - p, дальше?', thread_id=thread, context_token=token)
        self.card('А что дальше?', mode='method', thread=thread)
        self.assertEqual(self.last_payload()['history'],
                         [['У меня q1 = 400 - p, дальше?', self.reply]])

    def test_new_revision_starts_clean(self):
        thread = str(uuid.uuid4())
        self.card('Мой ход: q = 400 - p', mode='method', thread=thread)
        self.problem.statement += ' Добавлен пункт.'
        self.problem.save()
        self.card('А дальше?', mode='method', thread=thread)
        self.assertEqual(self.last_payload()['history'], [])

    def test_quote_and_attempt_only_where_needed(self):
        from problems.models import CatalogAttempt

        CatalogAttempt.objects.create(user=self.user, problem=self.problem, text='МОЙ_ХОД_42')
        self.card('Почему?', quote='Спрос второй группы', mode='theory')
        payload = self.last_payload()
        self.assertEqual(payload['quote'], ['statement', 'Спрос второй группы'])
        self.assertEqual(payload['student_attempt'], '')
        self.card('Проверь мой ход', mode='check')
        self.assertIn('МОЙ_ХОД_42', self.last_payload()['student_attempt'])

    def test_own_task_on_home(self):
        r = self.home('Дай полное решение. Спрос Q=12-P, MC=2, найди оптимальную цену монополиста.')
        self.assertEqual(r.json()['mode'], 'solve')
        ctx = self.last_payload()['context']
        self.assertTrue(ctx['own'])
        self.assertNotIn('reference_solution', ctx)

    def test_negation_keeps_independence(self):
        for text in ['Полное решение не нужно, только подтолкни', 'Без ответа, я сам хочу',
                     'Не показывай решение, просто направь']:
            self.assertEqual(policy.intent_of(text, has_task=True), 'hint', text)
        self.assertEqual(policy.intent_of('Не нужно решение. Ладно, теперь реши полностью',
                                          has_task=True), 'solve')


class ScoreTests(_Base):
    def test_scores_in_any_form(self):
        for bad in ['За этот пункт я бы дал 7/10.', 'Тут семь баллов.', 'Оценка 3 из 5.',
                    'Я бы оценил это в 7 баллов.', 'Получаешь 12 баллов из 20.']:
            self.assertEqual(service.why_rejected(bad, 'check', self.problem, 'проверь'), 'score', bad)

    def test_fraction_in_math_is_not_a_score(self):
        for ok in ['Налог делится как 1/2 на покупателей.', 'Доля 3/4 рынка у первой фирмы.']:
            self.assertEqual(service.why_rejected(ok, 'check', self.problem, 'проверь'), '', ok)


class MoneyTests(_Base):
    def test_project_cap_counts_every_kind(self):
        AiUsageLog.objects.create(user=self.user, kind='catalog_check', model_name='glm-5.3',
                                  cost_usd=meter.cap_usd())
        with patch.object(meter, 'is_free', return_value=False):
            r = self.home('Объясни эластичность').json()
        self.assertEqual(r['error_kind'], 'budget')
        self.assertEqual(self.seen, [])

    def test_fake_usage_is_not_money(self):
        AiUsageLog.objects.create(user=self.user, kind='assistant', model_name='glm-5.3',
                                  provider='fake', cost_usd=meter.cap_usd())
        self.assertEqual(meter.spent_month(), 0)

    def test_unknown_price_refuses(self):
        with patch.object(meter, 'is_free', return_value=False), \
                override_settings(ASSISTANT_MODEL='no-such-model'):
            r = self.home('Объясни эластичность').json()
        self.assertEqual(r['error_kind'], 'price')
        self.assertEqual(self.seen, [])

    def test_upper_cost_grows_with_input(self):
        small = meter.upper_cost('glm-5.3', 1500, 1000)
        big = meter.upper_cost('glm-5.3', 1500, 40000)
        self.assertLess(small, big)

    def test_fake_only_for_staff_unless_allowed(self):
        with override_settings(ASSISTANT_FAKE_FOR='staff'):
            r = self.home('Объясни эластичность').json()
            self.assertEqual(r['reply'], service.OFF_TEXT)
            self.assertEqual(self.seen, [])
            r = self.home('Открой %d' % self.problem.pk).json()
            self.assertEqual(r['mode'], 'find')


class FactTests(_Base):
    def setUp(self):
        super().setUp()
        from olympiads.models import (FactSource, Olympiad, OlympiadBenefit, OlympiadEvent,
                                      OlympiadStage, UniversityProgram)

        self.src = FactSource.objects.create(url='https://example.invalid/vp', title='Положение')
        self.vp = Olympiad.objects.create(slug='vp', name_full='ВП', name_short='ВП',
                                          organizer='Кто-то', is_published=True)
        self.stage = OlympiadStage.objects.create(olympiad=self.vp, code='final', name='Заключительный')
        OlympiadEvent.objects.create(olympiad=self.vp, stage=self.stage, academic_year='2025/26',
                                     date_start=date(2026, 2, 14), date_status='confirmed',
                                     source=self.src)
        prog = UniversityProgram.objects.create(university_name='Вуз', university_short='ВУЗ-А',
                                                program_name='Экономика')
        OlympiadBenefit.objects.create(olympiad=self.vp, program=prog, admission_year=2027,
                                       benefit_type='bvi', who_gets='winners',
                                       confirm_min_score=75, source=self.src)

    def test_old_season_is_marked_as_estimate(self):
        r = self.home('Когда финал ВП?').json()
        self.assertIn('ориентир', r['reply'])
        self.assertIn('2025/26', r['reply'])

    def test_bvi_from_benefits_not_from_tour_date(self):
        r = self.home('ВП даёт БВИ в ВУЗ-А?').json()
        self.assertIn('ВУЗ-А', r['reply'])
        self.assertIn('Без вступительных', r['reply'])
        self.assertNotIn('14.02.2026', r['reply'])
        self.assertEqual(self.seen, [])

    def test_solve_request_with_olympiad_name_is_not_lore(self):
        self.card('Высшая проба, задача 3: дай полное решение')
        self.assertEqual(self.last_payload()['policy']['mode'], 'solve')


class VariantTests(_Base):
    def test_three_variants_two_long_equal(self):
        from olympiads.models import Olympiad, OlympiadVariant, OlympiadVariantItem

        mosh = Olympiad.objects.create(slug='mosh', name_full='МОШ', name_short='МОШ',
                                       organizer='Кто-то', is_published=True)
        variant = OlympiadVariant.objects.create(olympiad=mosh, year=2026, grade=9)
        base = 'Фирма продаёт товар. Спрос Q = 100 - P. Издержки TC = 10Q. Найдите выпуск. Пункт б: '
        texts = [base + 'налог 5.', base + 'налог 6.', 'Другое начало. ' + base + 'налог 5.']
        for n, text in enumerate(texts, 1):
            OlympiadVariantItem.objects.create(variant=variant, ref_key='m%d' % n,
                                               problem=make_problem(text), number='4',
                                               task_variant=str(n))
        r = self.home('МОШ 2026 9 класс №4, проверь мой ответ').json()
        self.assertEqual(r['mode'], 'variant')
        self.assertEqual(len(r['actions']), 3)
        self.assertIn('Отличие', r['reply'])
        self.assertEqual(self.seen, [])


class KnowledgeTests(_Knowledge, _Base):
    def test_hint_gets_probe_not_method(self):
        self.problem.statement = 'Две группы покупателей с разным спросом. Найди цену.'
        self.problem.save()
        self.card('Подскажи', mode='method')
        ev = self.last_payload()['permitted_evidence']
        card = [e for e in ev if e['id'] == 'm:T01'][0]
        self.assertIn('probe', card)
        self.assertNotIn('method', card)

    def test_solve_gets_method_and_related_tasks(self):
        self.problem.statement = 'Две группы покупателей с разным спросом. Найди цену.'
        self.problem.save()
        other = make_problem('Ещё две группы покупателей: найди суммарный спрос.')
        self.reply = 'Разбор.'
        out = self.card('Дай полное решение')
        ev = self.last_payload()['permitted_evidence']
        self.assertIn('method', [e for e in ev if e['id'] == 'm:T01'][0])
        self.assertIn('p:%d' % other.pk, [e['id'] for e in ev])
        self.assertEqual(out['actions'][0]['problem_id'], other.pk)

    def test_check_on_card_gets_no_unasked_task_links(self):
        # Показ 20.12.2026: к каждому намёку и проверке на карточке шли три чужие задачи.
        self.problem.statement = 'Две группы покупателей с разным спросом. Найди цену.'
        self.problem.save()
        make_problem('Ещё две группы покупателей: найди суммарный спрос.')
        self.reply = 'Сложение верное, проверь цену отсечения второй группы.'
        out = self.card('я сложил спрос: Q = 70 - 3P, проверь')
        self.assertEqual(out['mode'], 'check')
        self.assertEqual(out['actions'], [])

    def test_check_runs_with_high_reasoning_hint_with_default(self):
        # Решение 20.12.2026: в проверке модель ошибалась в счёте на low.
        from django.conf import settings

        from problems.ai import providers

        efforts = []
        plain = self.fake

        def fake(blocks, text):
            efforts.append(providers.reasoning_effort(settings))
            return plain(blocks, text)

        self.fake = fake
        with override_settings(AI_REASONING_EFFORT='none'):
            self.reply = 'Сложение верное.'
            self.assertEqual(self.card('я сложил спрос: Q = 70 - 3P, проверь')['mode'], 'check')
            self.reply = 'Сложи по горизонтали.'
            self.assertEqual(self.card('с чего начать?')['mode'], 'hint')
        self.assertEqual(efforts, ['high', 'none'])

    def test_model_cannot_invent_ids(self):
        self.reply = 'Смотри.'

        def fake(blocks, text):
            self.seen.append((blocks, text))
            return json.dumps({'reply': 'Смотри.', 'evidence_ids': ['m:T01', 'm:EVIL'],
                               'action_ids': ['p999999', 'map'], 'clarify': None})

        self.problem.statement = 'Две группы покупателей.'
        self.problem.save()
        with override_settings(AI_FAKE_REPLY=fake):
            r = self.client.post(reverse('catalog:api_chat'), json.dumps(
                {'message': 'Объясни склейку', 'mode': 'theory', 'problem_id': self.problem.pk}),
                content_type='application/json').json()
        self.assertEqual(r['evidence_ids'], ['m:T01'])
        self.assertEqual([a['id'] for a in r['actions']], ['map'])

    def test_plan_gets_tasks_and_where_to_check(self):
        self.home('Готовлюсь к МОШ, 9 класс, дай план подготовки по группам покупателей')
        ev = self.last_payload()['permitted_evidence']
        kinds = {e['kind'] for e in ev}
        # Плюс бюджет времени ученика (kind='time'), когда план собран из задач банка.
        self.assertLessEqual({'method', 'lore', 'task'}, kinds)
        self.assertLessEqual(kinds, {'method', 'lore', 'task', 'time', 'glossary'})
        self.assertNotIn('url', str(self.last_payload()))

    def test_no_knowledge_dir_means_no_cards(self):
        with override_settings(ASSISTANT_KNOWLEDGE_DIR=''):
            self.assertEqual(evidence.methods_for('две группы покупателей', 'hint'), [])


@skipUnless(connection.vendor == 'postgresql', 'гонку двух вкладок проверяем на PostgreSQL')
@override_settings(**FLAGS)
class TwoTabsTests(TransactionTestCase):
    def test_same_key_two_threads_one_call(self):
        user = make_user('tabs_a')
        calls = []
        barrier = threading.Barrier(2)

        def fake(blocks, text):
            calls.append(1)
            return json.dumps({'reply': 'Ок.', 'evidence_ids': [], 'action_ids': [], 'clarify': None})

        key = str(uuid.uuid4())
        out = []

        def go():
            from django.db import connections
            barrier.wait()
            try:
                out.append(service.turn(user, {'text': 'Объясни налог', 'turn_uuid': key}, 'home'))
            finally:
                connections.close_all()

        with override_settings(AI_FAKE_REPLY=fake, ASSISTANT_PILOT_USER_IDS=[user.pk]):
            threads = [threading.Thread(target=go) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(o['delivery_status'] for o in out)[0] in ('in_progress', 'new',
                                                                           'repeat'), True)
        self.assertEqual(ChatTurn.objects.filter(client_uuid=key).count(), 1)


class RollbackOrderTests(_Base):
    """Откат кода без отката 0090: старый код пишет реплику без новых колонок.

    20.12.2026 проверено на PostgreSQL: без значения по умолчанию в базе вставка
    кода main падала NOT NULL на effective_mode, и чат карточки ломался у всех.
    """

    NEW = ('client_uuid', 'surface', 'effective_mode', 'revision', 'envelope')

    def test_insert_without_new_columns_gets_db_defaults(self):
        turn = ChatTurn(user=self.user, user_text='вопрос', reply='ответ')
        fields = [f for f in ChatTurn._meta.concrete_fields
                  if not f.primary_key and f.name not in self.NEW]
        values = [f.get_db_prep_save(f.pre_save(turn, True), connection) for f in fields]
        table = connection.ops.quote_name(ChatTurn._meta.db_table)
        cols = ', '.join(connection.ops.quote_name(f.column) for f in fields)
        marks = ', '.join(['%s'] * len(fields))
        # Имена таблицы и колонок из _meta модели и в кавычках, значения параметрами.
        sql = 'INSERT INTO %s (%s) VALUES (%s)' % (table, cols, marks)  # nosec B608
        with connection.cursor() as cur:
            cur.execute(sql, values)
        row = ChatTurn.objects.get(user=self.user, user_text='вопрос')
        self.assertEqual((row.surface, row.effective_mode, row.revision, row.envelope),
                         ('', '', '', {}))
