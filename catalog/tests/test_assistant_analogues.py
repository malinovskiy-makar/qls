"""Решения похожих задач банка перед моделью и длина истории (ADR 0186)."""
import uuid
from unittest import mock

from django.test import override_settings

from catalog.assistant import analogues
from problems.ai.providers import ProviderError
from problems.tests.factories import make_problem

from .test_assistant import CANARY_SOLUTION
from .test_assistant_agent import _Agent

LONG = 'Прибыль максимальна там, где предельная выручка равна предельным издержкам; проверяем край и закрытие. '
TAX = ('Монополист производит чай. Спрос $Q = 120 - 2P$, издержки $TC = 10Q$. Государство вводит потоварный налог 6 на единицу. '
       'Найдите цену, выпуск и сборы от налога, а также потери общества.')


@override_settings(ASSISTANT_ANALOGUES=True)
class AnaloguesTests(_Agent):
    def setUp(self):
        super().setUp()
        self.addCleanup(analogues._STATE.update, index=None, built=0.0, busy=False)
        self.tax = make_problem(TAX, answer='P = 38', title='Чай и налог', solution=LONG * 4 + 'ОБРАЗЕЦ-НАЛОГ')
        self.trade = make_problem('Две страны производят сукно и вино, найдите выигрыш от торговли и общую КПВ.', answer='7',
                                  title='Сукно и вино', solution=LONG * 4 + 'ОБРАЗЕЦ-ТОРГОВЛЯ')
        for n in range(8):
            make_problem('Инфляция в стране %d составила несколько процентов, найдите реальный ВВП и дефлятор.' % n,
                         answer='3', title='ВВП %d' % n, solution=LONG * 4)
        analogues.index(wait=True)

    def found(self):
        return (self.state().get('solved_examples') or {}).get('found') or []

    def test_close_solution_reaches_the_model_for_own_condition(self):
        self.ask('Реши: монополист шьёт шапки, спрос $Q = 90 - P$, издержки $TC = 20Q$, введён потоварный налог на единицу. '
                 'Найдите цену, выпуск, сборы от налога и потери общества.', ['Решаю.'])
        self.assertIn('ОБРАЗЕЦ-НАЛОГ', self.found()[0]['solution'])
        self.assertNotIn('same_task', self.found()[0])
        self.assertNotIn('ОБРАЗЕЦ-ТОРГОВЛЯ', str(self.found()))

    def test_same_task_brings_its_answer_and_closes_it(self):
        out = self.done(self.ask('Дай намёк. ' + TAX, ['Цена равна $P = 38$.'], ['Начни с предельной выручки.']))
        self.assertTrue(self.found()[0]['same_task'])
        self.assertNotIn('38', out['reply'])

    def test_variant_with_other_numbers_is_not_the_same_task(self):
        self.ask('Реши. ' + TAX.replace('налог 6', 'налог 8'), ['Решаю.'])
        self.assertIn('ОБРАЗЕЦ-НАЛОГ', self.found()[0]['solution'])
        self.assertNotIn('same_task', self.found()[0])
        self.assertNotIn('answer', self.found()[0])

    def test_same_numbers_in_other_places_or_a_new_limit_is_another_task(self):
        """Спрос Q = 120 - 2P и налог 6 против Q = 120 - 6P и налога 2: числа те же, ответ другой."""
        for text, same in ((TAX, True), ('Проверь. ' + TAX + ' Моё решение: P = 40, Q = 40.', True),
                           (TAX.replace('2P', '6P').replace('налог 6', 'налог 2'), False),
                           (TAX + ' Завод выпускает не больше 20 единиц.', False),
                           (TAX + ' Объём должен быть целым.', False),
                           (TAX + ' Продавать можно только поштучно.', False)):
            with self.subTest(text[-60:]):
                self.assertIn((self.tax, same), analogues.find(text))

    def test_variants_of_one_task_give_one_example(self):
        make_problem(TAX.replace('налог 6', 'налог 12'), answer='P = 41', title='Чай и налог 2', solution=LONG * 4 + 'ВТОРОЙ')
        analogues.index(wait=True)
        self.ask('Реши. ' + TAX, ['Решаю.'])
        self.assertTrue(self.found()[0]['same_task'])
        self.assertNotIn('ВТОРОЙ', str(self.found()))

    def test_short_condition_made_of_common_words_knows_itself(self):
        for n in range(100):
            make_problem('Найдите цену и выпуск монополиста, если спрос линейный, вариант %d.' % n, answer='1', solution=LONG * 4)
        text = 'Найдите цену и выпуск монополиста, если спрос линейный, а завод кирпичный платит пошлину 77.'
        same = make_problem(text, answer='5', title='Кирпич', solution=LONG * 4 + 'ОБРАЗЕЦ-КИРПИЧ')
        analogues.index(wait=True)
        self.assertEqual(analogues.find(text)[0], (same, True))

    def test_homework_twin_is_not_shown(self):
        from unittest import mock

        from catalog.assistant import service
        with mock.patch.object(service, '_homework', side_effect=lambda user, p: p.pk == self.tax.pk):
            self.ask('Проверь моё решение, $P = 40$. ' + TAX, ['Смотрю.'])
        self.assertNotIn('ОБРАЗЕЦ-НАЛОГ', str(self.rounds))

    def test_unreviewed_and_hidden_solutions_stay_out(self):
        type(self.tax).objects.filter(pk=self.tax.pk).update(solution_needs_review=True)
        type(self.trade).objects.filter(pk=self.trade.pk).update(hidden_pending_review=True)
        self.ask('Реши. ' + TAX, ['Решаю.'])          # указатель старый: права сверяем с базой каждый раз
        self.assertNotIn('ОБРАЗЕЦ', str(self.rounds))

    def test_task_with_a_foreign_solution_is_not_an_example(self):
        with mock.patch.object(analogues, 'SHIFTED', frozenset([self.tax.pk])):
            self.ask('Реши. ' + TAX, ['Решаю.'])
        self.assertNotIn('ОБРАЗЕЦ-НАЛОГ', str(self.rounds))

    def test_olympiad_kit_task_is_a_model_only_example(self):
        from olympiads.models import Olympiad, OlympiadVariant, OlympiadVariantItem

        type(self.tax).objects.filter(pk=self.tax.pk).update(status='draft', hidden_pending_review=True)
        kit = OlympiadVariant.objects.create(olympiad=Olympiad.objects.create(slug='x', name_short='Икс', kind='other'), year=2024)
        item = OlympiadVariantItem.objects.create(variant=kit, ref_key='x:1', problem=self.tax)
        self.ask('Реши. ' + TAX, ['Решаю.'])
        self.assertIn('ОБРАЗЕЦ-НАЛОГ', str(self.found()))
        for change in ({'quality': 'flagged'}, {'quality': 'clean', 'excluded': True}):
            type(item).objects.filter(pk=item.pk).update(**change)
            self.ask('Реши. ' + TAX, ['Решаю.'])
            self.assertNotIn('ОБРАЗЕЦ-НАЛОГ', str(self.found()), change)

    def test_talk_theory_and_search_get_nothing(self):
        for text in ('Почему монополист не работает на неэластичном участке?', 'Подбери пять задач на налог для монополии',
                     'Когда региональный этап ВсОШ?'):
            self.ask(text, ['Ок.'])
            self.assertEqual(self.found(), [], text)

    def test_card_uses_ready_neighbours_and_check_gets_the_author_solution(self):
        self.problem.similar_problems.add(self.tax)
        self.ask('Проверь: у меня $MR = 100 - 4Q$', ['Верно.'], problem_id=self.problem.pk)
        self.assertIn('ОБРАЗЕЦ-НАЛОГ', str(self.found()))
        self.assertIn(CANARY_SOLUTION, self.state()['open_task']['closed_solution']['solution'])

    def test_flag_off_changes_nothing(self):
        with override_settings(ASSISTANT_ANALOGUES=False):
            self.ask('Проверь: у меня $MR = 100 - 4Q$', ['Верно.'], problem_id=self.problem.pk)
        self.assertNotIn('solved_examples', self.state())
        self.assertNotIn('closed_solution', self.state()['open_task'])

    def test_index_is_built_in_the_background_once(self):
        from unittest import mock

        analogues._STATE.update(index=None, built=0.0, busy=False)
        with mock.patch.object(analogues.threading, 'Thread') as thread:
            self.assertIsNone(analogues.index())
            self.assertIsNone(analogues.index())
        self.assertEqual(thread.call_count, 1)


class ToolsForTheQuestionTests(_Agent):
    def names(self, text):
        self.ask(text, ['Ок.'])
        return {t['function']['name'] for t in self.rounds[-1][1]}

    def test_olympiad_question_has_no_deep_work(self):
        self.assertFalse({'think_harder', 'calculate'} & self.names('а во сколько начинается рег в клг'))
        self.assertLessEqual({'think_harder', 'calculate'}, self.names('на рег нужно 45 из 100, у меня 60 процентов из 80'))
        # Проверку сервер узнал по словам и включил внимательный режим сам: круга на think_harder больше нет.
        names = self.names('проверь: MR = 10')
        self.assertIn('calculate', names)
        self.assertNotIn('think_harder', names)


class HistoryTests(_Agent):
    def test_longer_history_is_a_setting(self):
        thread = str(uuid.uuid4())
        with override_settings(ASSISTANT_HISTORY=20):
            for n in range(6):
                self.ask('вопрос %d' % n, ['ответ %d.' % n], thread_id=thread)
        self.assertEqual(len(self.rounds[-1][0][1:-1]), 10)

    def test_failed_answer_does_not_go_over_the_limit(self):
        """Согласие обещает не больше шести прошлых сообщений, сорванный ответ входит в них."""
        thread = str(uuid.uuid4())
        for n in range(4):
            self.ask('вопрос %d' % n, ['ответ %d.' % n], thread_id=thread)
        self.ask('условие задачи', [ProviderError('нет связи')], thread_id=thread)
        self.ask('дай ещё намёк', ['Вот он.'], thread_id=thread)
        past = self.rounds[-1][0][1:-1]
        self.assertEqual(len(past), 6)
        self.assertEqual(past[-2]['content'], 'условие задачи')

    def test_old_long_replies_do_not_pile_up(self):
        thread = str(uuid.uuid4())
        with override_settings(ASSISTANT_HISTORY=20):
            for n in range(7):
                self.ask('вопрос %d' % n, ['Спрос падает, а цена растёт. ' * 250], thread_id=thread)
        self.assertEqual(len(self.rounds[-1][0][1:-1]), 6)
