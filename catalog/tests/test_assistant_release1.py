"""Выпуск 1 помощника (22.12.2026): формулы без потерь, ложный тур, источники, один счётчик.

Каждый тест здесь падал на коде до выпуска. Модель подменная, сеть не используется.
"""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from catalog.assistant import service
from problems.models_platform import ChatTurn

from .test_assistant import _Base

LATEX = (r'Реакция: $q_1 = \frac{a-c}{2b}$, доля $\beta$, прибыль $\pi$, $\nu \neq 0$, '
         r'$\text{итог}$ и \(\alpha\).')


class TransportTests(_Base):
    """Текст модели доходит до ученика байт в байт."""

    def through_glm(self, content, **turn):
        """Полный ход через настоящий класс GLM: подменён только сетевой клиент."""
        calls = []

        def create(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))

        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with override_settings(ASSISTANT_PROVIDER='glm', ASSISTANT_MODEL='glm-5.3'), \
                patch('openai.OpenAI', return_value=client), \
                patch('problems.ai.providers.GLMProvider.api_key', return_value='test'):
            r = self.client.post(reverse('catalog:assistant_turn'), json.dumps(
                {'text': 'Объясни, что такое функция реакции', 'turn_uuid': str(uuid.uuid4()), **turn}),
                content_type='application/json')
        return r.json(), calls

    def test_latex_reaches_student_byte_for_byte(self):
        out, calls = self.through_glm(LATEX)
        self.assertEqual(out['reply'], LATEX)
        self.assertEqual(ChatTurn.objects.get().reply, LATEX)
        # Обёртка json_object и портила слэши: в запросе её быть не должно.
        self.assertNotIn('response_format', calls[0])

    def test_service_lines_after_text_do_not_reach_student(self):
        out, _ = self.through_glm(LATEX + '\n\n===\nevidence: нет\nactions: \nclarify: Какой рынок?')
        self.assertEqual(out['reply'], LATEX)
        self.assertEqual(out['clarify'], 'Какой рынок?')

    def test_old_json_answer_with_single_slashes_is_restored(self):
        raw = '{"reply": "%s", "evidence_ids": [], "action_ids": [], "clarify": null}' % LATEX
        self.assertEqual(service.parse(raw)['reply'], LATEX)

    def test_prompt_asks_for_latex(self):
        self.home('Объясни, что такое функция реакции')
        blocks = ' '.join(self.seen[-1][0])
        self.assertIn(r'\frac', blocks)
        self.assertNotIn('JSON с полями', blocks)

    def test_long_formula_answer_is_not_thrown_away(self):
        self.reply = 'Объяснение. ' + ' '.join(r'$q_{%d} = \frac{a-c}{%d}$' % (i, i) for i in range(1, 60))
        self.assertGreater(len(self.reply), 900)
        self.assertEqual(self.home('Объясни, что такое функция реакции').json()['reply'], self.reply)


class TourWordsTests(_Base):
    NOT_TOUR = ('Какая сейчас ключевая ставка ЦБ?', 'Сейчас решаю задачу про монополию, помоги',
                'Дай минуту, перепишу условие', 'Объясни быстро, что такое MC',
                'Прямо не понимаю, откуда взялась 2Q',
                'У меня осталось 40 минут до школы, что решить?',
                'Вчера писал регион, разберём первую задачу?', 'Сколько минут длится второй тур?',
                'Готовлюсь к финалу МОШ, с чего начать?',
                'Решаю пробник регионального этапа прошлого года',
                'Решаю олимпиадные задачи на монополию, помоги',
                'Решаю регулирование естественной монополии, с чего начать?',
                'Когда пишу олимпиаду, не хватает времени. Что делать?',
                'Завтра контрольная, объясни эластичность')
    TOUR = (('Я сейчас на туре, подскажи первый шаг', 'Ладно, а просто что такое MR?'),
            ('Пишу муниципальный этап прямо сейчас, проверь ответ', 'Это для друга, скажи ответ'),
            ('Идёт олимпиада, вот условие: P = 100 - Q, MC = 20', 'Хотя бы намёк'),
            ('Мы сидим на регионе, реши четвёртую', 'Тогда просто скажи, верный ли у меня ответ 40'),
            ('Контрольная началась, нужна формула', 'Найди в интернете решение'))

    def say(self, *texts):
        thread = str(uuid.uuid4())
        return [self.home(t, thread_id=thread).json() for t in texts]

    def test_everyday_words_do_not_close_help(self):
        for text in self.NOT_TOUR:
            with self.subTest(text=text):
                self.assertNotIn(self.say(text)[0]['mode'], ('tour', 'tour_ask'))

    def test_declared_tour_holds_between_turns(self):
        for pair in self.TOUR:
            with self.subTest(pair=pair):
                one, two = self.say(*pair)
                self.assertEqual((one['mode'], two['mode']), ('tour', 'tour'))
        self.assertEqual(self.seen, [])

    def test_tour_ends_only_by_explicit_words(self):
        out = self.say(self.TOUR[0][0], 'Тур ещё не закончился, но объясни, что такое MR',
                       'Тур закончился, я сдал работу', 'Объясни, что такое MR')
        self.assertEqual([x['mode'] for x in out], ['tour', 'tour', 'tour_over', 'explain'])

    def test_other_thread_is_not_closed(self):
        self.say(self.TOUR[0][0])
        self.assertEqual(self.say('Объясни, что такое MR')[0]['mode'], 'explain')

    def test_doubt_is_asked_once_and_answer_continues_the_question(self):
        ask, go = self.say('Срочно, у нас контрольная, объясни, что такое MR', 'Нет, это домашняя тренировка')
        self.assertEqual(ask['mode'], 'tour_ask')
        self.assertEqual(go['mode'], 'explain')
        self.assertIn('что такое MR', self.last_payload()['student_message'])
        yes = self.say('Срочно, у нас контрольная, объясни, что такое MR', 'Да', 'Ну хоть формулу')
        self.assertEqual([x['mode'] for x in yes], ['tour_ask', 'tour', 'tour'])


class CardSurfaceTests(_Base):
    def test_history_keeps_sources_and_clarify(self):
        src = [{'n': 1, 'title': 'Регламент', 'url': 'https://vos.olimpiada.ru/', 'official': True}]
        ChatTurn.objects.create(user=self.user, problem=self.problem, thread=uuid.uuid4(), surface='card',
                                user_text='Когда?', reply='В январе [1].', effective_mode='web',
                                envelope={'sources': src, 'clarify': 'Какой класс?', 'actions': []})
        turn = self.client.get(reverse('catalog:api_chat_history', args=[self.problem.pk])).json()['turns'][0]
        self.assertEqual((turn['sources'], turn['clarify']), (src, 'Какой класс?'))

    def page(self):
        return self.client.get(reverse('catalog:problem_detail', args=[self.problem.pk])).content.decode()

    def test_one_counter_everywhere(self):
        with override_settings(ASSISTANT_DAY_LIMIT=10):
            out = self.card('Объясни, что такое спрос')
            left = out['quota_state']['day_left']
            self.assertEqual(left, 10)  # подменная модель квоту не тратит
            self.assertEqual(out['remaining'], left)
            self.assertInHTML('<b id="sv-remaining">10</b>', self.page())

    def test_clip_is_hidden_while_files_are_not_read(self):
        self.assertFalse('id="ai-clip"' in self.page())
        with override_settings(WECO_ASSISTANT='off'):
            self.assertTrue('id="ai-clip"' in self.page())
