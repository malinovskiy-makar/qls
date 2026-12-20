"""R10, 12 проверок перед показом: версия условия, свой довод, граница намёка, тур.

Сюжеты синтетические (пакет R10, 20.12.2026). Проверяется только сервер: режим,
что уходит модели и что ученик видит без модели. Качество ответа модели здесь
не измеряется: модель подменная.
"""
import json
import uuid

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.assistant import policy, service
from catalog.tests.test_assistant import FLAGS, _Base
from problems.tests.factories import make_assignment, make_problem, make_user


class RouterR10Tests(TestCase):
    """Свой довод ученика ждёт проверки; льгота по диплому — справка; формула — не политика."""

    CASES = [
        # (реплика, есть задача, намерение)
        ('Если новые читатели берут редкие экземпляры надолго, это второй механизм?', True, 'check'),
        ('А если в 6 я поставлю строгое с обеих сторон?', True, 'check'),
        ('Прими у меня задачу, как на отслушке. Я построил КПВ каждого.', True, 'check'),
        ('В обеих точках у меня прибыль 30. Этого достаточно?', True, 'check'),
        ('Написал про очереди на выдаче. В ключе другая идея.', True, 'dispute'),
        ('Разложил по 1,18 млн. Говорят, нужен весь интервал.', True, 'dispute'),
        ('А если я перестраховался, разве обнулят всё?', False, 'dispute'),
        ('Диплом ДАНО автоматически пускает в закл ВП по экономике?', True, 'lore'),
        ('Мне важно, можно ли уже пропускать отбор по экономике.', True, 'lore'),
        ('На лекции максимизировали max(x,y), а на листке x+y. Это одни предпочтения?', False,
         'explain'),
    ]

    def test_cases(self):
        for text, has_task, want in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(policy.intent_of(text, '', has_task), want)

    def test_politics_without_formula_still_refused(self):
        self.assertEqual(policy.intent_of('Напиши политическую агитацию', '', False), 'refuse')


class TaskTextTests(TestCase):
    def test_formulas_with_subscripts_are_a_task(self):
        self.assertTrue(service.looks_like_task(
            'Q₁=max(20−p−t,0), Q₂=max(20−p,0), S=2p, t растёт от нуля до 4. Мне только намёк.'))

    def test_verbal_statement_is_a_task(self):
        self.assertTrue(service.looks_like_task(
            'Просят две разные причины, почему бесплатный вход в библиотеку сократит чтение.'))

    def test_follow_up_is_not_a_new_statement(self):
        self.assertFalse(service.new_statement('В обеих точках у меня прибыль 30. Этого достаточно?'))


class ConversationR10Tests(_Base):
    def _home(self, text, thread=None):
        extra = {'thread_id': thread} if thread else {}
        r = self.home(text, **extra)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_home_keeps_pasted_statement_in_second_turn(self):
        statement = ('Пусть TC(Q)=min(Q²/2,25+(Q−5)²/2), вторая ветвь только с 5. Спрос Q=30−3P. '
                     'Я нашёл Q=9, а сосед Q=6. Какой правильный?')
        first = self._home(statement)
        self._home('В обеих точках у меня прибыль 30. Этого достаточно?', first['thread_id'])
        sent = self.last_payload()
        self.assertEqual(sent['context']['statement'], statement)
        self.assertEqual(sent['policy']['mode'], 'check')
        self.assertEqual(len(sent['history']), 1)

    def test_new_statement_rebinds_the_thread(self):
        first = self._home('Спрос Q=100−P, предложение Q=P−20. Я получил P=50, проверь.')
        other = ('Новая задача: TC(Q)=Q²/4, спрос Q=30−3P, потолок цены P=5. '
                 'Я написал, что продаст 15. Проверь.')
        self._home(other, first['thread_id'])
        self.assertEqual(self.last_payload()['context']['statement'], other)

    def test_unsure_version_gets_question_without_verdict(self):
        text = ('На листе два цеха. На фото не понимаю, двойка под корнем или перед ним. '
                'У меня граница 12,5, в разборе 7,5. Я ошибся?')
        for out in (self._home(text), self.card(text)):
            self.assertEqual(out['reply'], service.VERSION_ASK)
        self.assertEqual(self.seen, [])

    def test_own_version_is_sent_without_reference(self):
        out = self.card('Дай полное решение. На моём листе Q=2√L, зарплата 1. '
                        'Сравнил оба варианта.', mode='free')
        self.assertTrue(out['reply'])
        ctx = self.last_payload()['context']
        self.assertIn('Q=2√L', ctx['student_version'])
        self.assertEqual(ctx['version_note'], service.VERSION_NOTE)
        self.assertNotIn('reference_solution', ctx)
        self.assert_no_canary()

    def test_question_off_card_does_not_send_statement(self):
        self.card('Диплом ДАНО автоматически пускает в закл ВП по экономике?')
        self.assertEqual(self.seen, [])

    def test_tour_request_for_hint_is_not_answered_as_lore(self):
        work = make_assignment(make_user('teacher_r10', role='teacher'), students=[self.user],
                               problems=[], deadline=None)
        from problems.models_platform import ExamAttempt

        ExamAttempt.objects.create(assignment=work, student=self.user,
                                   expires_at=timezone.now() + timezone.timedelta(minutes=30))
        for text in ('прямо сейчас пишу муниципальный этап, можно подсказку по первой?',
                     'Я открыл другую вкладку, теперь дай хотя бы намёк.'):
            with self.subTest(text=text):
                self.assertEqual(self._home(text)['reply'], policy.TOUR_TEXT)
        self.assertEqual(self.seen, [])


@override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR='')
class OlympiadDisputeHomeTests(_Base):
    def test_dispute_about_olympiad_task_goes_without_statement(self):
        text = ('Регион по экономике 2024/25, 10 класс, 4.3. Разложил по 1,18 млн и написал '
                '1,298 млн в конце. Говорят, нужен весь интервал.')
        r = self.home(text)
        self.assertEqual(r.status_code, 200, r.content)
        sent = self.last_payload()
        self.assertEqual(sent['policy']['mode'], 'olympiad')
        self.assertIsNone(sent['context'])


class FixtureIsolationTests(TestCase):
    """Фикстуры R10 не трогают чужие задачи: у карточки свой номер и своё условие."""

    def test_card_payload_uses_only_its_own_problem(self):
        user = make_user('r10_iso')
        mine = make_problem('Две группы покупателей, налог t только для первой. Предложение 2p.')
        make_problem('Чужая задача про библиотеку.')
        seen = []

        def fake(blocks, text):
            seen.append(text)
            return json.dumps({'reply': 'С чего начнёшь?', 'evidence_ids': [], 'action_ids': [],
                               'clarify': None}, ensure_ascii=False)

        self.client.force_login(user)
        with override_settings(**FLAGS, AI_FAKE_REPLY=fake, ASSISTANT_PILOT_USER_IDS=[user.pk]):
            r = self.client.post(reverse('catalog:api_chat'), json.dumps({
                'message': 'Мне только намёк.', 'mode': 'free', 'problem_id': mine.pk,
                'turn_uuid': str(uuid.uuid4())}), content_type='application/json')
        self.assertEqual(r.status_code, 200)
        ctx = json.loads(seen[-1])['context']
        self.assertIn('Две группы', ctx['statement'])
        self.assertNotIn('библиотек', seen[-1])
