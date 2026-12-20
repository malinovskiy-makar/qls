"""Проверки независимого ревью R5 (Codex, 20.12.2026): файл R5/test_review.py дословно.

Ожидания не менялись. Все данные вымышленные, только подменный поставщик.
"""
# ruff: noqa
import json
import uuid
from django.test import override_settings
from django.utils import timezone
from catalog.tests.test_assistant import _Base
from catalog.assistant import context, service, policy
from problems.tests.factories import make_problem, make_assignment, make_user
from problems.models_platform import ExamAttempt
from problems.models import CatalogAttempt

class R4Review(_Base):
    def timer(self):
        a = make_assignment(make_user('test_teacher', role='teacher'),
                            students=[self.user], problems=[], deadline=None)
        ExamAttempt.objects.create(assignment=a, student=self.user,
            expires_at=timezone.now()+timezone.timedelta(minutes=10))

    def test_01_tour_plan(self):
        self.timer()
        self.card('Готовлюсь к МОШ, расскажи, как решать эту задачу')
        self.assertEqual(len(self.seen), 0)

    def test_02_tour_home(self):
        self.timer()
        self.home('У монополиста спрос Q=12-P. При каком выпуске прибыль максимальна?')
        self.assertEqual(len(self.seen), 0)

    def test_03_old_solution(self):
        thread = str(uuid.uuid4())
        self.reply = 'Выделили квадрат, оптимум равен 917.'
        self.card('Реши полностью', thread=thread)
        self.reply = 'Что делаем первым?'
        self.card('только намёк', thread=thread)
        self.assertNotIn('917', str(self.last_payload()['history']))

    def test_04_new_task(self):
        other = make_problem('Теперь другая задача с акцизом.')
        thread = str(uuid.uuid4())
        self.home('Моя попытка A987, подскажи', thread_id=thread,
                  context_token=context.issue(self.user,self.problem)['context_token'])
        self.home('Подскажи',thread_id=thread,
                  context_token=context.issue(self.user,other)['context_token'])
        self.assertNotIn('A987', str(self.last_payload()['history']))

    def test_05_quote(self):
        self.card('Почему?', quote='Спрос покупателей X42')
        self.assertIn('X42', str(self.last_payload()))

    def test_06_card_retry(self):
        k = str(uuid.uuid4())
        for i in range(2):
            self.card('Подскажи', turn_uuid=k)
        self.assertEqual(len(self.seen), 1)

    def test_07_repeat_actions(self):
        k = str(uuid.uuid4())
        def send():
            return self.home(f'Открой {self.problem.pk}', turn_uuid=k).json()
        one, two = send(), send()
        self.assertTrue(one['actions'])
        self.assertEqual(one['actions'],two['actions'])

    def test_08_plan_context(self):
        with override_settings(ASSISTANT_RETRIEVAL=True):
            self.home('Готовлюсь к МОШ, 9 класс, три часа на монополию в неделю, дай план подготовки')
        p = self.last_payload()
        self.assertTrue(p['permitted_evidence'] or p['allowed_actions'])

    def test_09_replay_after_timer(self):
        self.reply = 'Полный разбор с результатом 917.'
        k = str(uuid.uuid4())
        token = context.issue(self.user,self.problem)['context_token']
        def go():
            return self.home('Реши полностью',turn_uuid=k,context_token=token).json()
        self.assertIn('917',go()['reply'])
        self.timer()
        self.assertNotIn('917',go()['reply'])

    def test_10_plain_ask(self):
        self.home('Дай полное решение. Спрос Q=12-P, MC=2, найди оптимальную цену монополиста.')
        self.assertEqual(len(self.seen), 1)

    def test_11_score(self):
        self.assertTrue(service.why_rejected('За этот пункт я бы дал 7/10.', 'check', self.problem, 'проверь'))

    def test_12_card_actions(self):
        data = self.card('Открой %d' % self.problem.pk)
        self.assertTrue(data.get('actions'))

    def test_13_number(self):
        data = self.home('№%d' % self.problem.pk).json()
        self.assertEqual(data['mode'],'find')

    def test_14_no_spoiler(self):
        self.assertNotEqual(policy.intent_of('Полное решение не нужно, только подтолкни',has_task=True),'solve')

    def test_15_declared_tour(self):
        self.card('Я сейчас пишу МОШ, дай полное решение')
        self.assertEqual(len(self.seen),0)

    def test_16_unrelated_attempt(self):
        CatalogAttempt.objects.create(user=self.user,problem=self.problem,text='PAST_ATTEMPT')
        self.card('Объясни, что такое спрос')
        self.assertNotIn('PAST_ATTEMPT', str(self.last_payload()))

    def test_17_no_spoiler_control(self):
        self.card('Дай только намёк')
        self.assert_no_canary()

    def test_18_tour_control(self):
        self.timer()
        self.card('Реши полностью')
        self.assertFalse(self.seen)

    def test_19_revision_control(self):
        token = context.issue(self.user,self.problem)['context_token']
        self.problem.statement='Условие изменилось'
        self.problem.save()
        self.home('Подскажи',context_token=token)
        self.assertFalse(self.seen)

    def test_20_plan_guard(self):
        self.assertTrue(service.why_rejected('Я бы оценил это в 7 баллов.', 'check', self.problem, 'проверь'))

