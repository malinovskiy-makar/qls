"""Проверка работы по листам в три шага: переписать, решить, сверить (catalog/assistant/review.py). Сети и денег нет."""
import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from catalog.assistant import agent, board, context, review
from problems.ai.providers import ProviderError
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem

from .test_assistant_agent import call
from .test_assistant_files import _Files, images_in

CONDITION = ('Монополист продаёт товар на рынке со спросом Q = 100 - P, издержки фирмы TC = 20Q. Государство вводит потоварный налог 10 '
             'на производителя. Найди цену и выпуск после налога.')
WORK = '1| $P = 100 - Q$\n2| $MR = 100 - 2Q$\n3| $100 - 2Q = 30$\n4| $Q = 35, P = 65$'
SOLVED = '1. MR = 100 - 2Q\n2. MC = 30\nОБЯЗАТЕЛЬНО: максимум прибыли\nОТВЕТ: Q = 35, P = 65'


@override_settings(ASSISTANT_CHECK_STEPS=True, ASSISTANT_ANALOGUES=False)
class ReviewTests(_Files):
    def setUp(self):
        super().setUp()
        self.calls = []

    def helper(self, work=WORK, solved=SOLVED):
        """Отдельные вызовы: переписчик и решающий."""
        def reply(system, text):
            kind = 'read' if system[0] == review.READ else 'solve'
            self.calls.append((kind, text))
            out = work if kind == 'read' else solved
            if isinstance(out, Exception):
                raise out
            return out
        return override_settings(AI_FAKE_REPLY=reply)

    def kinds(self):
        return sorted(kind for kind, _ in self.calls)

    def test_work_is_read_and_solved_before_the_model_judges(self):
        with self.helper():
            out = self.done(self.talk('Проверь моё решение. ' + CONDITION, ['Ход верен.'], attachment_refs=[self.page()]))
        self.assertEqual((out['reply'], out['mode']), ('Ход верен.', 'check'))
        self.assertEqual(self.kinds(), ['read', 'solve'])
        state = self.state()
        self.assertIn('3| $100 - 2Q = 30$', state['work_read']['pages'])
        self.assertIn('MC = 30', state['own_solution']['text'])
        self.assertEqual(len(images_in(self.rounds[0][0])), 1)              # лист остаётся перед моделью
        # Решающий не видел работы, переписчик не видел условия.
        said = dict(self.calls)
        self.assertNotIn('MR', said['solve'])
        self.assertNotIn('Монополист', said['read'])
        self.assertNotIn('MC = 30', json.dumps(out, ensure_ascii=False))
        self.assertIn('Страница 1', ChatTurn.objects.get().envelope['read'])

    def test_effort_of_a_turn_with_pages_is_its_own(self):
        seen, real = [], agent.core.converse

        def converse(*a, **k):
            seen.append(k['effort'])
            return real(*a, **k)

        with self.helper(), override_settings(ASSISTANT_CHECK_EFFORT='medium'), mock.patch.object(agent.core, 'converse', converse):
            self.done(self.talk('Проверь моё решение. ' + CONDITION, ['Ход верен.'], attachment_refs=[self.page()]))
            self.done(self.talk('Что такое эластичность?', ['Это отклик.']))
        self.assertEqual(seen, ['medium', 'high'])

    def test_separate_solution_can_be_switched_off(self):
        with self.helper(), override_settings(ASSISTANT_SOLVE_MODEL='off'):
            self.done(self.talk('Проверь моё решение. ' + CONDITION, ['Ход верен.'], attachment_refs=[self.page()]))
        self.assertEqual(self.kinds(), ['read'])
        self.assertNotIn('own_solution', self.state())

    def test_check_button_is_careful_without_an_extra_round(self):
        with self.helper():
            self.done(self.talk(CONDITION, ['Ход верен.'], attachment_refs=[self.page()], explicit_action='check'))
        self.assertIn('deep_work', self.state())
        self.assertNotIn('think_harder', [t['function']['name'] for t in self.rounds[0][1]])

    def test_second_look_at_the_same_page_is_free(self):
        pk = self.page()
        with self.helper():
            self.talk('Проверь. ' + CONDITION, ['Ход верен.'], attachment_refs=[pk])
            self.done(self.talk('Проверь ещё раз. ' + CONDITION, ['Ход верен.'], attachment_refs=[pk]))
        self.assertEqual(self.kinds().count('read'), 1)
        self.assertIn('work_read', self.state())

    def test_condition_on_the_page_is_enough(self):
        with self.helper(work='1| УСЛОВИЕ: ' + CONDITION + '\n2| $MR = 100 - 2Q$'):
            self.done(self.talk('проверь', ['Начало верное.'], attachment_refs=[self.page()]))
        self.assertIn('Монополист', dict(self.calls)['solve'])
        self.assertIn('own_solution', self.state())

    def test_board_condition_without_numbers_is_solved(self):
        told = 'Почему банку выгоднее безналичные расчёты вкладчиков? Назови две причины.'
        with self.helper(work='1| УСЛОВИЕ: Олимпиада по экономике, писать запрещено\n2| Выгоднее вклады'):
            self.done(self.talk('Найди ошибку в моём решении.' + board.STATEMENT + told, ['Верно.'], attachment_refs=[self.page()],
                                explicit_action='check'))
        self.assertEqual(dict(self.calls)['solve'], told)

    def test_without_condition_nothing_is_invented(self):
        with self.helper():
            self.done(self.talk('проверь', ['Пришли условие.'], attachment_refs=[self.page()]))
        self.assertEqual(self.kinds(), ['read'])
        self.assertIn('condition', self.state())
        self.assertNotIn('own_solution', self.state())

    def test_author_solution_replaces_our_own(self):
        problem = make_problem(CONDITION, answer='P = 65', solution='Прибыль максимальна при MR = MC + t. ' * 12, difficulty=3)
        with self.helper(), override_settings(ASSISTANT_ANALOGUES=True):
            token = context.issue(self.user, problem)['context_token']
            self.done(self.talk('Проверь моё решение', ['Ход верен.'], attachment_refs=[self.page()], context_token=token))
        self.assertEqual(self.kinds(), ['read'])
        self.assertIn('closed_solution', self.state()['open_task'])

    def test_doubtful_place_still_needs_the_student(self):
        work = '1| $Q = ⟦16|76⟧$'
        with self.helper(work=work):
            events = self.talk('Проверь. ' + CONDITION, [call('confirm_reading', page=1, top=0, bottom=40, text='$Q = 16$')],
                               attachment_refs=[self.page()])
        self.assertEqual(self.done(events)['reading']['text'], '$Q = 16$')

    def test_corrected_number_reaches_the_solver(self):
        """Прочли 16, ученик поправил на 76: решаем с 76 и сверяем с ней же."""
        work = '1| УСЛОВИЕ: ' + CONDITION.replace('100 - P', '16 - P') + '\n2| $MR = 100 - 2Q$'
        said = CONDITION.replace('100 - P', '76 - P')
        with self.helper(work=work):
            self.done(self.talk('Верно', ['Смотрю.'], attachment_refs=[self.page()], explicit_action='check',
                                reading=said))
        self.assertIn('Q = 76 - P', dict(self.calls)['solve'])
        self.assertIn('Q = 76 - P', self.state()['work_read']['pages'])

    def test_failed_reading_falls_back_to_the_old_way(self):
        with self.helper(work='Извините, не могу прочитать.', solved=ProviderError('нет связи')):
            self.done(self.talk('Проверь. ' + CONDITION, ['Смотрю на лист.'], attachment_refs=[self.page()]))
        state = self.state()
        self.assertNotIn('work_read', state)
        self.assertNotIn('own_solution', state)

    def test_question_about_a_photo_and_switched_off_flag_cost_nothing(self):
        with self.helper():
            self.talk('что здесь написано?', ['Условие.'], attachment_refs=[self.page()])
            with override_settings(ASSISTANT_CHECK_STEPS=False):
                self.talk('проверь', ['Ход.'], attachment_refs=[self.page()])
        self.assertEqual(self.calls, [])


class ParsingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_reading_is_recognised_or_refused(self):
        self.assertEqual(review.lines('ПУСТО'), '')
        self.assertIsNone(review.lines('На листе решение задачи о монополии.'))
        self.assertEqual(review.lines('```\n1| a\n\n 2 | b\n```'), '1| a\n2| b')

    def test_doubtful_and_crossed_out_lines_are_not_recounted(self):
        text = '1| $2+2=4$\n2| ~~5+5=11~~ $P=30$\n3| $Q=⟦16|76⟧$\n4| ГРАФИК: оси P и Q\n5| УСЛОВИЕ: спрос'
        self.assertEqual(review.plain(text), '$2+2=4$\n$P=30$')
        self.assertEqual(review.doubts(text), ['⟦16|76⟧'])

    def test_student_correction_goes_into_the_reading(self):
        text = '1| УСЛОВИЕ: спрос Q = 16 - P\n2| $MR = 16 - 2Q$\n3| $Q = 4$'
        fixed, stale = review.corrected(text, 'спрос Q = 16 - P', 'спрос Q = 76 - P')
        self.assertEqual(fixed.splitlines(), ['1| УСЛОВИЕ: спрос Q = 76 - P', '2| $MR = 16 - 2Q$', '3| $Q = 4$'])
        self.assertEqual(stale, {'16'})
        self.assertEqual(review.corrected(text, '', 'Верно')[0], text)

    def test_correction_in_one_line_and_correction_we_cannot_place(self):
        text = '1| УСЛОВИЕ: спрос $p = 16 - q$\n2| $q = 16$'
        fixed, _ = review.corrected(text, 'p = 16 - q\nq = 16', 'p = 76 - q, q = 16')
        self.assertIn('p = 76 - q', fixed)
        fixed, stale = review.corrected(text, 'p = 16 - q\nq = 16', 'там семьдесят шесть, то есть 76, а не 16')
        self.assertIn('важнее строк выше: там семьдесят шесть', fixed)
        self.assertIn('16', stale)               # по старому числу условие не решаем

    def test_unfinished_solution_is_not_used(self):
        self.assertIsNone(review.solution('1. MR = 100 - 2Q'))
        self.assertEqual(review.solution('1. ход\n**ОТВЕТ:** Q = 35')[1], 'Q = 35')
