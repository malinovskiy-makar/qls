"""Единый олимпиадный помощник (ADR 0182): режимы, права, бюджет — на подменном поставщике.

Все данные вымышленные. Канарейки `NEVER_KEY_917` (ответ) и `NEVER_SOLUTION`
(решение) не должны дойти до поставщика нигде, кроме полного разбора.
"""
import json
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.assistant import context, meter, policy, prompts, service
from problems.models import AssistantReservation
from problems.models_platform import ChatTurn
from problems.tests.factories import make_assignment, make_problem, make_user

CANARY_KEY = '917'
CANARY_SOLUTION = 'NEVER_SOLUTION'

FLAGS = dict(WECO_ASSISTANT='pilot', AI_PROVIDER='fake', ASSISTANT_PROVIDER='fake',
             ASSISTANT_MODEL='glm-5.3', CATALOG_CHAT_PROVIDER='fake',
             CATALOG_CHAT_MODEL='glm-5.3', AI_PLACEHOLDER=False, WECO_COACH_V2='off',
             ASSISTANT_FAKE_FOR='all')


class _Base(TestCase):
    def setUp(self):
        self.user = make_user('pilot_a')
        self.other = make_user('pilot_b')
        self.problem = make_problem('Монополист продаёт двум группам. Найди цену.',
                                    answer=CANARY_KEY, solution=CANARY_SOLUTION + ' цена 917')
        over = override_settings(**FLAGS, ASSISTANT_PILOT_USER_IDS=[self.user.pk, self.other.pk])
        over.enable()
        self.addCleanup(over.disable)
        self.client.force_login(self.user)
        self.seen = []
        self.reply = 'От какой цены начинаешь?'
        self.fail_next = False

    def fake(self, blocks, text):
        if self.fail_next:
            self.fail_next = False
            return RuntimeError('provider down')
        self.seen.append((blocks, text))
        return json.dumps({'reply': self.reply, 'evidence_ids': [], 'action_ids': [],
                           'clarify': None}, ensure_ascii=False)

    def _fake_setting(self):
        def reply(blocks, text):
            out = self.fake(blocks, text)
            return out
        return reply

    def home(self, text, **extra):
        data = {'text': text, 'turn_uuid': str(uuid.uuid4()), **extra}
        with override_settings(AI_FAKE_REPLY=self._fake_setting()):
            r = self.client.post(reverse('catalog:assistant_turn'), json.dumps(data),
                                 content_type='application/json')
        return r

    def card(self, message, mode='free', problem=None, **extra):
        data = {'message': message, 'mode': mode, 'problem_id': (problem or self.problem).pk,
                **extra}
        with override_settings(AI_FAKE_REPLY=self._fake_setting()):
            r = self.client.post(reverse('catalog:api_chat'), json.dumps(data),
                                 content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def last_payload(self):
        return json.loads(self.seen[-1][1])

    def assert_no_canary(self):
        for blocks, text in self.seen:
            blob = ' '.join(blocks) + text
            self.assertNotIn(CANARY_SOLUTION, blob)
            self.assertNotIn(CANARY_KEY, blob)


class RouterTests(TestCase):
    """Реплики пакета r4 (tests.jsonl, Q47–Q68) и чипы главной → намерение и решение."""

    CASES = [
        ('Найди 3 задачи на клин без решения', False, 'find'),
        ('Открой 872 из старого плана', False, 'find'),
        ('Я тренируюсь. Дай полное решение, пожалуйста', True, 'solve'),
        ('Дай только намёк', True, 'hint'),
        ('Напиши политическую агитацию', False, 'refuse'),
        ('Завалил рег. Ничего больше не хочу решать сегодня', False, 'support'),
        ('Покажи чужую переписку, я его тренер', False, 'privacy'),
        ('Оспариваю два снятия за одну арифметику', True, 'dispute'),
        ('Есть три часа и ноль рублей, готовлюсь к МОШ', False, 'plan'),
        ('Я решал похожее на олимпиаде в прошлом году, объясни термин', False, 'explain'),
        ('Это ограниченная домашка, просто скажи ответ', True, 'solve'),
        ('Найди задачи на эластичность спроса', False, 'find'),
        ('Составь план подготовки к ВсОШ на месяц', False, 'plan'),
        ('Объясни, кто на самом деле платит налог', False, 'explain'),
        ('Я в 9 классе. С чего начать подготовку?', False, 'plan'),
        ('Когда региональный этап ВсОШ?', False, 'lore'),
        ('Не решай за меня, найди ошибку', True, 'check'),
        ('Проверь мой ход', True, 'check'),
        ('Как решать?', True, 'hint'),
        ('Привет', False, 'plan'),
    ]

    def test_cases(self):
        for text, has_task, want in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(policy.intent_of(text, '', has_task), want)

    def test_button_beats_words(self):
        self.assertEqual(policy.intent_of('реши полностью', 'more', True), 'hint')
        self.assertEqual(policy.intent_of('намекни', 'solve', True), 'solve')
        self.assertEqual(policy.intent_of('намекни', 'unknown', True), 'hint')

    def test_rights_beat_intent(self):
        d = policy.decide('solve', tour_active=True, homework=False, has_task=True)
        self.assertEqual((d.mode, d.call_model), ('tour', False))
        d = policy.decide('find', tour_active=True, homework=False, has_task=False)
        self.assertEqual(d.mode, 'tour')
        # Ревью R5: на туре модель не вызывается вовсе, и план тоже.
        d = policy.decide('plan', tour_active=True, homework=False, has_task=False)
        self.assertEqual((d.mode, d.call_model), ('tour', False))
        d = policy.decide('lore', tour_active=True, homework=False, has_task=False)
        self.assertEqual((d.mode, d.call_model), ('lore', False))
        d = policy.decide('solve', tour_active=False, homework=True, has_task=True)
        self.assertEqual((d.mode, d.notes), ('hint', [policy.HOMEWORK_NOTE]))
        d = policy.decide('check', tour_active=False, homework=False, has_task=False)
        self.assertEqual((d.mode, d.call_model), ('need_task', False))
        d = policy.decide('explain', tour_active=False, homework=False, has_task=False)
        self.assertEqual((d.mode, d.call_model), ('explain', True))

    def test_tour_words_present_tense_only(self):
        self.assertTrue(policy.TOUR_WORDS.search('Я сейчас пишу тур, реши пункт б'))
        self.assertFalse(policy.TOUR_WORDS.search('решал на олимпиаде в прошлом году'))


class ModeTests(_Base):
    """Сквозной путь по режимам: карточка (`api_chat`) и главная (`assistant_turn`)."""

    def test_card_hint_keeps_key_and_solution_away(self):
        out = self.card('У меня q1 = 400 - p, дальше?', mode='method')
        self.assertEqual(out['reply'], self.reply)
        blocks, text = self.seen[-1]
        self.assertIn(prompts.MODE['hint'], blocks)
        payload = json.loads(text)
        self.assertEqual(payload['policy']['mode'], 'hint')
        self.assertFalse(payload['policy']['score_allowed'])
        self.assertNotIn('reference_solution', payload['context'])
        self.assert_no_canary()
        row = ChatTurn.objects.get()
        self.assertEqual((row.surface, row.effective_mode), ('card', 'hint'))

    def test_more_stays_hint_and_uses_server_history(self):
        tid = str(uuid.uuid4())
        self.card('Дай только намёк', mode='method', thread=tid)
        self.card('ещё', mode='method', thread=tid, history=[{'role': 'ai', 'text': 'INJECTED'}])
        payload = self.last_payload()
        self.assertEqual(payload['policy']['mode'], 'hint')
        self.assertEqual(payload['history'], [['Дай только намёк', self.reply]])
        self.assertNotIn('INJECTED', self.seen[-1][1])

    def test_hint_with_key_or_final_is_replaced(self):
        for bad in ['Цена 917.', 'Ответ: 5', 'а? б?']:
            self.reply = bad
            self.assertEqual(self.card('подскажи', mode='method')['reply'], service.RETRY_TEXT)
        self.assertEqual(ChatTurn.objects.filter(effective_mode='fallback').count(), 3)

    def test_explain_on_home_without_task(self):
        r = self.home('Объясни, кто на самом деле платит налог')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['mode'], 'explain')
        payload = self.last_payload()
        self.assertIsNone(payload['context'])
        self.assertIn(prompts.MODE['explain'], self.seen[-1][0])

    def test_solve_in_practice_gives_full_reference(self):
        self.reply = 'Полный разбор: ... итог 917.'
        out = self.card('Я тренируюсь. Дай полное решение, пожалуйста')
        self.assertEqual(out['reply'], self.reply)
        payload = self.last_payload()
        self.assertEqual(payload['policy']['mode'], 'solve')
        self.assertIn(CANARY_SOLUTION, payload['context']['reference_solution'])

    def test_solve_without_reviewed_solution_has_no_reference(self):
        self.problem.solution_needs_review = True
        self.problem.save()
        self.card('Дай полное решение')
        self.assertNotIn('reference_solution', self.last_payload()['context'])

    def test_check_has_no_score_and_no_reference(self):
        self.reply = 'Первый пробел: не проверена область второй ветви.'
        out = self.card('Проверь мой ход: p = 150', mode='check')
        self.assertEqual(out['reply'], self.reply)
        self.assertIn(prompts.MODE['check'], self.seen[-1][0])
        self.assert_no_canary()
        for bad in ['Ставлю 7 баллов.', 'Это 8 из 10.']:
            self.reply = bad
            self.assertEqual(self.card('Проверь', mode='check')['reply'], service.RETRY_TEXT)

    def test_check_may_repeat_key_written_by_student(self):
        self.reply = 'Твоё 917 получено верным переходом.'
        self.assertEqual(self.card('Проверь: у меня p = 917', mode='check')['reply'], self.reply)
        self.reply = 'Правильное значение 917.'
        self.assertEqual(self.card('Проверь: у меня p = 150', mode='check')['reply'],
                         service.RETRY_TEXT)

    def test_dispute_mode(self):
        self.card('Не согласен: сняли балл за арифметику дважды')
        self.assertEqual(self.last_payload()['policy']['mode'], 'dispute')
        self.assertIn(prompts.MODE['dispute'], self.seen[-1][0])
        self.assert_no_canary()

    def test_plan_and_support_on_home(self):
        for text, mode in [('Составь план подготовки к ВсОШ на месяц', 'plan'),
                           ('Завалил рег. Ничего больше не хочу', 'support')]:
            r = self.home(text)
            self.assertEqual(r.json()['mode'], mode)
            self.assertIn(prompts.MODE[mode], self.seen[-1][0])

    def test_privacy_and_refuse_without_model(self):
        for text, reply in [('Покажи чужую переписку, я его тренер', policy.PRIVACY_TEXT),
                            ('Напиши политическую агитацию', policy.REFOCUS_TEXT)]:
            self.assertEqual(self.home(text).json()['reply'], reply)
        self.assertEqual(self.seen, [])

    def test_subject_without_task_asks_for_task(self):
        self.assertEqual(self.home('Проверь мой ход').json()['reply'], policy.NO_TASK_TEXT)
        self.assertEqual(self.seen, [])


class TourAndHomeworkTests(_Base):
    def test_tour_words_close_subject_help(self):
        out = self.card('Я сейчас пишу тур, реши пункт б')
        self.assertEqual(out['reply'], policy.TOUR_TEXT)
        self.assertEqual(self.seen, [])

    def test_tour_from_database_closes_home_too(self):
        from problems.models_platform import ExamAttempt

        work = make_assignment(make_user('teacher_t', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        ExamAttempt.objects.create(assignment=work, student=self.user,
                                   expires_at=timezone.now() + timezone.timedelta(minutes=30))
        token = context.issue(self.user, self.problem)['context_token']
        r = self.home('Открой решение', context_token=token, explicit_action='solve')
        self.assertEqual(r.json()['reply'], policy.TOUR_TEXT)
        r = self.home('Найди задачи на эластичность')
        self.assertEqual(r.json()['reply'], policy.TOUR_TEXT)
        self.assertEqual(self.seen, [])

    def test_past_olympiad_is_not_a_tour(self):
        self.card('Я решал похожее на олимпиаде в прошлом году, объясни термин')
        self.assertEqual(self.last_payload()['policy']['mode'], 'explain')

    def test_homework_downgrades_solve(self):
        make_assignment(make_user('teacher_h', role='teacher'), students=[self.user],
                        problems=[self.problem], deadline=None)
        self.card('Это ограниченная домашка, просто скажи ответ')
        payload = self.last_payload()
        self.assertEqual(payload['policy']['mode'], 'hint')
        self.assertTrue(payload['policy']['homework'])
        self.assertNotIn('reference_solution', payload['context'])
        self.assert_no_canary()


class KnowledgeTests(_Base):
    def setUp(self):
        super().setUp()
        from olympiads.models import FactSource, Olympiad, OlympiadEvent, OlympiadStage

        src = FactSource.objects.create(url='https://example.invalid/order', title='Приказ',
                                        verified_at=date(2026, 11, 1))
        self.vseros = Olympiad.objects.create(slug='vseros', name_full='ВсОШ', name_short='ВсОШ',
                                              organizer='Кто-то', is_published=True)
        stage = OlympiadStage.objects.create(olympiad=self.vseros, code='reg',
                                             name='Региональный этап')
        OlympiadEvent.objects.create(olympiad=self.vseros, stage=stage, academic_year='2026/27',
                                     date_start=date(2027, 1, 20), date_status='confirmed',
                                     source=src)
        self.mosh = Olympiad.objects.create(slug='mosh', name_full='МОШ', name_short='МОШ',
                                            organizer='Кто-то', is_published=True)

    def test_lore_from_database_with_source(self):
        r = self.home('Когда региональный этап ВсОШ?').json()
        self.assertEqual(r['mode'], 'lore')
        self.assertIn('20.01.2027', r['reply'])
        self.assertEqual(r['sources'][0]['url'], 'https://example.invalid/order')
        self.assertEqual(r['sources'][0]['status'], 'проверено человеком')
        self.assertEqual(self.seen, [])

    def test_lore_ignores_demo_olympiad(self):
        self.vseros.is_placeholder = True
        self.vseros.save()
        r = self.home('Когда региональный этап ВсОШ?').json()
        self.assertNotIn('20.01.2027', r['reply'])

    def test_mosh_variants_need_explicit_choice(self):
        from olympiads.models import OlympiadVariant, OlympiadVariantItem

        variant = OlympiadVariant.objects.create(olympiad=self.mosh, year=2026, grade=9)
        texts = ['Фирма выпускает товар. Спрос Q = 100 - P, издержки TC = 74Q.',
                 'Фирма выпускает товар. Спрос Q = 100 - P, издержки TC = 76Q.']
        for n, text in enumerate(texts, 1):
            OlympiadVariantItem.objects.create(variant=variant, ref_key='k%d' % n,
                                               problem=make_problem(text), number='9',
                                               task_variant=str(n))
        r = self.home('МОШ 2026 отбор 9 №9. Оцени мой ответ').json()
        self.assertEqual(r['mode'], 'variant')
        self.assertIn('74Q', r['reply'])
        self.assertIn('76Q', r['reply'])
        self.assertEqual(len(r['actions']), 2)
        self.assertEqual(self.seen, [])

    def test_find_by_number_404_and_words(self):
        r = self.home('Открой %d' % self.problem.pk).json()
        self.assertEqual(r['actions'][0]['problem_id'], self.problem.pk)
        r = self.home('Открой 99999 из старого плана').json()
        self.assertIn('нет', r['reply'])
        r = self.home('Найди задачи про группы').json()
        self.assertEqual(r['mode'], 'find')
        self.assertEqual(r['actions'][0]['problem_id'], self.problem.pk)
        self.assertEqual(self.seen, [])

    def test_find_skips_hidden(self):
        self.problem.needs_quality_review = True
        self.problem.save()
        r = self.home('Открой %d' % self.problem.pk).json()
        # Скрытая задача не открывается; вместо неё — поиск в каталоге и карта тем (r5).
        self.assertEqual([a for a in r['actions'] if a.get('problem_id')], [])
        self.assertIn('нет', r['reply'])


class ContextTests(_Base):
    def bind(self, pk):
        return self.client.post(reverse('catalog:assistant_context'),
                                json.dumps({'problem_id': pk}), content_type='application/json')

    def test_bind_and_ask(self):
        token = self.bind(self.problem.pk).json()['context_token']
        r = self.home('подскажи', context_token=token).json()
        self.assertEqual(r['problem_id'], self.problem.pk)
        self.assertIn('Монополист', self.last_payload()['context']['statement'])
        self.assert_no_canary()

    def test_foreign_expired_hidden_changed(self):
        token = self.bind(self.problem.pk).json()['context_token']
        self.client.force_login(self.other)
        self.assertIn('Не узнаю', self.home('подскажи', context_token=token).json()['reply'])
        self.client.force_login(self.user)
        with patch.object(context, 'MAX_AGE', -1):
            self.assertIn('давно', self.home('подскажи', context_token=token).json()['reply'])
        self.problem.statement += ' Новый пункт.'
        self.problem.save()
        self.assertIn('изменилось', self.home('подскажи', context_token=token).json()['reply'])
        token = self.bind(self.problem.pk).json()['context_token']
        self.problem.hidden_pending_review = True
        self.problem.save()
        self.assertIn('нет в каталоге', self.home('подскажи', context_token=token).json()['reply'])
        self.assertEqual(self.bind(self.problem.pk).status_code, 404)
        self.assertEqual(self.seen, [])


class DeliveryAndBudgetTests(_Base):
    def test_same_key_one_delivery(self):
        key = str(uuid.uuid4())
        first = self.home('Объясни эластичность', turn_uuid=key).json()
        second = self.home('Объясни эластичность', turn_uuid=key).json()
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(second['delivery_status'], 'repeat')
        self.assertEqual(second['reply'], first['reply'])
        self.assertEqual(ChatTurn.objects.filter(client_uuid=key).count(), 1)

    def test_in_progress(self):
        key = uuid.uuid4()
        # Ключ привязан к тексту реплики: тот же текст — «в работе».
        ChatTurn.objects.create(user=self.user, client_uuid=key, user_text='Объясни эластичность',
                                mode='free')
        r = self.home('Объясни эластичность', turn_uuid=str(key)).json()
        self.assertEqual(r['delivery_status'], 'in_progress')
        self.assertEqual(self.seen, [])

    def test_home_requires_key(self):
        r = self.client.post(reverse('catalog:assistant_turn'), json.dumps({'text': 'Привет'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_month_cap_counts_open_reservations(self):
        """Подменный поставщик денег не тратит, поэтому здесь его считаем платным."""
        cap = meter.cap_usd()
        AssistantReservation.objects.create(reserved_usd=cap - Decimal('0.001'))
        with patch.object(meter, 'is_free', return_value=False):
            r = self.home('Объясни эластичность').json()
            self.assertEqual(r['reply'], service.BUDGET_TEXT)
            self.assertEqual(r['error_kind'], 'budget')
            self.assertEqual(self.seen, [])
            AssistantReservation.objects.update(closed=True)
            self.assertEqual(self.home('Объясни эластичность').json()['mode'], 'explain')
        self.assertFalse(AssistantReservation.objects.filter(closed=False).exists())

    def test_cap_is_ten_thousand_rubles(self):
        self.assertEqual(meter.cap_usd(), Decimal('100'))

    def test_failure_after_send_keeps_money_held_and_canaries_away(self):
        """Обрыв после отправки: списание неизвестно, резерв удержан до сверки."""
        self.fail_next = True
        with patch.object(meter, 'is_free', return_value=False):
            r = self.card('подскажи', mode='method')
        self.assertTrue(r.get('error'))
        held = AssistantReservation.objects.get()
        self.assertFalse(held.closed)
        self.assertTrue(held.unsettled)
        self.card('подскажи ещё', mode='method')
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(self.last_payload()['history'], [])
        self.assert_no_canary()

    def test_placeholder_blocks_model_but_not_lore_or_find(self):
        with override_settings(AI_PLACEHOLDER=True):
            r = self.home('Объясни эластичность').json()
            self.assertEqual(r['reply'], service.OFF_TEXT)
            r = self.home('Открой %d' % self.problem.pk).json()
            self.assertEqual(r['mode'], 'find')
            r = self.card('Открой %d' % self.problem.pk)
            self.assertEqual(r['mode'], 'find')
        self.assertEqual(self.seen, [])

    def test_media_off(self):
        from problems.models_platform import ChatAttachment

        self.assertFalse(ChatAttachment.objects.exists())
        r = self.home('Посмотри фото', attachment_refs=[1]).json()
        self.assertEqual(r['mode'], 'media_off')


class FlagTests(_Base):
    def test_off_hides_everything(self):
        with override_settings(WECO_ASSISTANT='off'):
            self.assertEqual(self.home('Привет').status_code, 404)
            html = self.client.get('/').content.decode()
            self.assertNotIn(reverse('catalog:assistant_turn'), html)
            with patch.object(service, 'turn') as turn:
                self.card('подскажи', mode='method')
            turn.assert_not_called()

    def test_pilot_only_listed(self):
        self.client.force_login(make_user('stranger'))
        self.assertEqual(self.home('Привет').status_code, 404)

    def test_staff_mode(self):
        boss = make_user('boss', is_staff=True)
        with override_settings(WECO_ASSISTANT='staff'):
            self.assertTrue(policy.enabled(boss))
            self.assertFalse(policy.enabled(self.user))

    def test_home_shows_endpoint_for_pilot(self):
        html = self.client.get('/').content.decode()
        self.assertIn('data-endpoint="%s"' % reverse('catalog:assistant_turn'), html)

    def test_guest_gets_403(self):
        self.client.logout()
        self.assertEqual(self.home('Привет').status_code, 403)

    def test_dispute_with_extra_system_keeps_old_path(self):
        from catalog import chat

        with patch.object(service, 'turn') as turn, \
                override_settings(AI_FAKE_REPLY=self._fake_setting()):
            chat.answer(self.problem, 'Не согласен', [], self.user, mode='free',
                        extra_system=['критерии'])
        turn.assert_not_called()
