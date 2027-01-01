"""Находки независимой проверки 28.12.2026 (F09–F46), которые легко вернуть случайной правкой. Сети и денег нет."""
import json
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase

from catalog import search_client
from catalog.assistant import agent, guard, memory, review, service, tools, web
from problems.models import ProblemPart
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem

from .test_assistant_agent import _Agent, call


def shown(text, **kw):
    gate = guard.Gate(**kw)
    return ''.join(gate.feed(text) + gate.flush())


class ScoreWordsTests(SimpleTestCase):
    def test_score_without_criteria_is_stopped_in_any_words(self):
        for text in ('Итого 8 баллов из 10.', 'Ты получишь 8 из 10.', 'За работу 8 из 10.', 'За эту работу поставят 8 баллов.',
                     'Оценка: 8/10.', '**Оценка:** $8/10$.', 'Твоя работа тянет на 8 баллов.', 'Ты наберёшь 8 баллов.'):
            self.assertEqual(shown(text), '', text)

    def test_other_numbers_are_not_scores(self):
        for text in ('Итого 8 тонн из 10.', 'Итого 2/3 дохода тратится на еду.', 'Ты получишь 8 из уравнения спроса.', 'Ты получишь Q = 8.',
                     'За работу фирма платит 8 рублей.', 'Проходной балл был 74 из 100.', 'Оценка спроса: 8 штук.',
                     'За это решение фирма заплатит 8 из своей прибыли.', 'Прибыль тянет на 8 миллионов.', 'За первый пункт дают до 3 баллов.'):
            self.assertEqual(shown(text), text, text)


class ForeignWordTests(SimpleTestCase):
    def test_english_word_before_a_number(self):
        self.assertTrue(guard.Gate._foreign('бюджет равен 182 и approaches 192, не достигая его'))
        self.assertFalse(guard.Gate._foreign('расписание на сайте vsosh 2026 года'))


class NoAnswerWordsTests(SimpleTestCase):
    def test_requests_without_answer(self):
        for text in ('Только подсказку', 'дай небольшую подсказку', 'Можно намёк?', 'намекни, где я ошибся', 'не называй число',
                     'проверь, но без ответа', 'Ещё одну подсказку', 'не говори мне итоговый результат', 'давай по одному шагу'):
            self.assertTrue(tools.no_answer(text), text)

    def test_other_requests_stay_open(self):
        for text in ('Мне не нужна подсказка, реши полностью', 'Подскажи, чему равна прибыль', 'Субсидия не даёт результата, почему?',
                     'Проверь моё решение', 'Почему график не показывает результат налога?', 'Что такое эластичность?', 'Реши полностью'):
            self.assertFalse(tools.no_answer(text), text)


class SheetTests(SimpleTestCase):
    def test_wrapped_line_of_a_sheet_is_kept(self):
        self.assertEqual(review.lines('Вот перепись:\n1| MR = 100 −\n2Q и MC = 20\n2| Q = 40'), '1| MR = 100 − 2Q и MC = 20\n2| Q = 40')

    def test_long_sheet_says_it_was_cut(self):
        text = review.lines('\n'.join('%d| %s' % (n, 'слово ' * 30) for n in range(1, 99)))
        self.assertTrue(review.doubts(text))
        self.assertIn('не поместился', text.splitlines()[-1])

    def test_answer_keeps_its_minus(self):
        self.assertEqual(review.solution('Ход.\nОТВЕТ: −12')[1], '−12')
        self.assertEqual(review.solution('Ход.\n**ОТВЕТ:** 12')[1], '12')

    def test_two_producers_share_letters(self):
        self.assertTrue(tools._CASES.search('У А y = 20 - x, у Б y = 36 - 3x, всего x = 6'))
        self.assertFalse(tools._CASES.search('у абонента Q = 20 - P, у банка P = 6'))


class ToolResultTests(SimpleTestCase):
    def test_long_result_stays_readable_json(self):
        out = json.loads(tools.Toolbox._out({'id': 7, 'statement': 'слово ' * 3000, 'parts': [{'label': 'б', 'answer': '5'}]}))
        self.assertEqual((out['id'], out['parts'][0]['answer']), (7, '5'))
        self.assertIn('[обрезано]', out['statement'])
        many = {'found': ['a' * 150 for _ in range(200)]}
        self.assertLessEqual(len(tools.Toolbox._out(many)), tools.RESULT_MAX + 20)

    def test_short_answer_after_a_long_block_reaches_the_model(self):
        page = '\n'.join(['шапка ' * 90, 'балл ' * 130, 'балл порог ' * 62, 'x ' * 340, 'порог 74', 'y ' * 340, 'z ' * 340])
        self.assertIn('порог 74', web.excerpt(page, 'балл порог 74', 2100))

    def test_memory_keeps_study_goals(self):
        for text in ('Готовлюсь к Высшей Пробе по экономике', 'Мне сложна национальная экономика'):
            self.assertEqual(memory.clean(text), text)
        for text in ('Зовут Иванова Мария', 'Национальность такая-то', 'Иван Петров готовится к Высшей Пробе'):
            self.assertRaises(memory.Refused, memory.clean, text)

    def test_broken_cache_does_not_break_search(self):
        cache = mock.Mock(get=mock.Mock(side_effect=ConnectionError), set=mock.Mock(side_effect=ConnectionError))
        vector = mock.Mock(tobytes=lambda: b'')
        with mock.patch.object(search_client, '_cache', return_value=cache), \
                mock.patch.object(search_client, '_post_encode', return_value=[vector]):
            self.assertIs(search_client.encode_one('монополия'), vector)


class RepeatTests(SimpleTestCase):
    def test_working_answer_is_not_called_lost(self):
        self.assertGreater(service.STALE_SECONDS, max(agent.LONG_SECONDS, agent.CHECK_SECONDS))

    def test_finished_refusal_gets_a_new_key(self):
        js = Path(settings.BASE_DIR, 'static/assistant/window.js').read_text(encoding='utf-8')
        self.assertTrue(re.search(r"error_kind !== 'limit'\) \{ t\.key = uid\(\); failed", js))
        self.assertIn("if (x.d.delivery_status === 'failed') t.key = uid();", js)


class TurnTests(_Agent):
    def test_unreviewed_solution_of_parts_stays_out(self):
        task = make_problem('Найди равновесие.', answer='5', solution='Ход НЕПРОВЕРЕН.')
        ProblemPart.objects.create(problem=task, label='а', statement='цена', answer='5', solution='Пункт НЕПРОВЕРЕН.')
        type(task).objects.filter(pk=task.pk).update(solution_needs_review=True)
        self.ask('Покажи полное решение', [call('task_solution', id=task.pk)], ['Решаю сам.'], problem_id=task.pk)
        self.assertNotIn('НЕПРОВЕРЕН', str(self.rounds))

    def test_every_wrong_sum_is_named(self):
        notes = self.done(self.ask('Правильно? 90/3=31. И ещё 40/2=21.', ['Строки вижу.']))['notes']
        self.assertEqual(sum('Сервер пересчитал' in n for n in notes), 2)

    def test_cut_answer_is_marked_for_the_model(self):
        first = self.done(self.ask('Разбери налог подробно', ['Начало разбора.']))
        turn = ChatTurn.objects.get(client_uuid=first['turn_uuid'])
        turn.envelope['notes'] = [agent.CUT_NOTE]
        turn.save()
        self.ask('продолжай', ['Дальше.'], thread_id=str(turn.thread))
        self.assertIn('Начало разбора. […ответ оборвался', str(self.rounds[-1][0]))

    def test_work_on_another_task_gives_no_score(self):
        box = tools.Toolbox(user=self.user, turn=None, text='Сколько баллов мне поставят?', said='MR = 100 - 2Q, Q = 25')
        self.assertFalse(box._solution_seen())
        box = tools.Toolbox(user=self.user, turn=None, text='Сколько баллов мне поставят?', tried='MR = 100 - 2Q, Q = 25')
        self.assertTrue(box._solution_seen())
