"""Добивка 31.10: данные раздела олимпиад, этапы Д6–Д9.

Задачи S4 собираются так же, как в `test_day_D` (номера не меньше
`bank_fix.S4_FIRST`). Текст 60009 — как лежит в базе площадки.
"""
from django.test import TestCase

from olympiads.models import OlympiadVariantItem

from .test_day_D import DayMixin

# 60009 (ВсОШ 2025/26, 2 тур, задание 5): после пунктов — сноска.
LEAD_60009 = (
    'Каждая из фирм может вложить $FC = 100$ коинов в научные исследования. '
    'В результате с вероятностью 1/2 ей (независимо¹ от успеха конкурента) '
    'удастся разработать новую технологию.\n\nКаждая фирма стремится '
    'максимизировать математическое ожидание своей суммарной прибыли.')
PARTS_60009 = [
    ('а', 'Будут ли фирмы инвестировать в исследования? Какова вероятность того, '
          'что в отрасли появится новая технология?', 5),
    ('б', 'Государство приняло антимонопольный закон. Как это повлияет на '
          'вероятность появления новой технологии в отрасли по сравнению с '
          'пунктом а)? (В какую сторону и на сколько она изменится?)', 7),
]
NOTE_60009 = ('¹Вероятность того, что из двух *независимых* событий произойдут '
              'оба, равна произведению вероятностей этих событий.')
STATEMENT_60009 = (LEAD_60009 + '\n\nа) (5 баллов) ' + PARTS_60009[0][1]
                   + '\n\nб) (7 баллов) ' + PARTS_60009[1][1] + '\n\n' + NOTE_60009)


class BlockAnywhereTests(DayMixin, TestCase):
    """Д6: блок пунктов вырезается из любого места условия, сноска остаётся."""

    command = 'split_statement_parts'

    def test_60009_parts_cut_footnote_kept(self):
        problem = self.add(STATEMENT_60009, PARTS_60009)
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, LEAD_60009 + '\n\n' + NOTE_60009)
        self.assertNotIn('Будут ли фирмы', problem.statement)

    def test_extra_paragraph_inside_block_is_not_cut(self):
        statement = (LEAD_60009 + '\n\nа) ' + PARTS_60009[0][1]
                     + '\n\nВставка внутри блока.\n\nб) ' + PARTS_60009[1][1]
                     + '\n\n' + NOTE_60009)
        problem = self.add(statement, PARTS_60009)
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, statement)
        self.assertEqual(problem.olympiad_items.get().quality, 'flagged')

    def test_block_ending_mid_line_is_not_cut(self):
        statement = (LEAD_60009 + '\n\nа) ' + PARTS_60009[0][1]
                     + '\n\nб) ' + PARTS_60009[1][1] + ' Хвост на той же строке.')
        problem = self.add(statement, PARTS_60009)
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, statement)

    def test_label_kind_and_end_marks_are_not_loss(self):
        statement = 'Что такое ипотека?\n\nа) Залог недвижимости.;\nB. Ценная бумага,\n\nСноска.'
        problem = self.add(statement, [('a', 'Залог недвижимости', None),
                                       ('в', 'Ценная бумага', None)])
        # «в» — третья метка, «B.» — вторая: блок не совпал.
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, statement)
        other = self.add('Что такое ипотека?\n\nа) Залог недвижимости.;\nB) Ценная бумага,\n\nСноска.',
                         [('A', 'Залог недвижимости', None), ('b', 'Ценная бумага', None)])
        self.run_cmd('--apply')
        other.refresh_from_db()
        self.assertEqual(other.statement, 'Что такое ипотека?\n\nСноска.')
        # Порядковый номер другим алфавитом — тот же вид метки: «1)» = «а».
        third = self.add('Верно ли?\n\n1) Верно\n2) Неверно',
                         [('а', 'Верно', None), ('б', 'Неверно', None)])
        self.run_cmd('--apply')
        third.refresh_from_db()
        self.assertEqual(third.statement, 'Верно ли?')

    def test_short_option_text_in_statement_is_not_parts_inside(self):
        statement = 'Если спрос снизится, курс валюты:'
        problem = self.add(statement, [('1', 'снизится', None), ('2', 'вырастет', None)])
        item = problem.olympiad_items.get()
        item.quality, item.quality_reasons = 'flagged', ['пункты в условии не совпали с пунктами задачи']
        item.save()
        self.run_cmd('--apply')
        item.refresh_from_db()
        problem.refresh_from_db()
        self.assertEqual(problem.statement, statement)
        self.assertEqual(item.quality_reasons, [])

    def test_fixed_problem_loses_own_flag_keeps_others(self):
        problem = self.add(STATEMENT_60009, PARTS_60009)
        item = problem.olympiad_items.get()
        item.quality = OlympiadVariantItem.Quality.FLAGGED
        item.quality_reasons = ['пункты в условии не совпали с пунктами задачи',
                                'числа не сверены со страницей']
        item.save()
        out = self.run_cmd('--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality_reasons, ['числа не сверены со страницей'])
        self.assertEqual(item.quality, 'flagged')
        self.assertIn('пометка Д2 снята (пункты больше не в условии): 1', out)
        item.quality_reasons = ['пункты в условии не совпали с пунктами задачи']
        item.save()
        self.run_cmd('--apply')
        item.refresh_from_db()
        self.assertEqual((item.quality, item.quality_reasons), ('clean', []))

    def test_second_run_changes_nothing(self):
        self.add(STATEMENT_60009, PARTS_60009)
        self.run_cmd('--apply')
        out = self.run_cmd('--apply')
        self.assertIn('Условий укорочено: 0', out)
        self.assertIn('Позиций с новой пометкой: 0', out)
        self.assertIn('снята (пункты больше не в условии): 0', out)


# 60034 (ВсОШ, тест): варианты строками условия, «+B) … (отмечено)».
LEAD_60034 = ('Размер налога должен соотноситься с величиной дохода и богатства '
              'налогоплательщика. Этот принцип налогообложения называется:')
OPTIONS_60034 = ('- A) принципом выгоды;\n'
                 '- +B) принципом платежеспособности; (отмечено)\n'
                 '- C) справедливостью по горизонтали;\n'
                 '- D) принципом нейтральности.')


class GuardTests(TestCase):
    """Сторож правки: новое слово, новое число, потерянный рисунок, сломанная формула."""

    def test_cut_and_move_pass(self):
        from olympiads import text_guard
        before = {'statement': 'Цена $p = 5$.\n\nа) Найдите $Q$.', 'part': ''}
        after = {'statement': 'Цена $p = 5$.', 'part': 'Найдите $Q$.'}
        self.assertEqual(text_guard.violations(before, after), [])

    def test_new_word_and_new_number_are_rejected(self):
        from olympiads import text_guard
        before = {'statement': 'Цена равна 5 рублям.'}
        self.assertTrue(text_guard.violations(before, {'statement': 'Цена равна 5 долларам.'}))
        self.assertTrue(text_guard.violations(before, {'statement': 'Цена равна 6 рублям.'}))
        found = text_guard.violations(before, {'statement': 'Цена равна 50 долларам.'})
        self.assertEqual(len(found), 2, found)

    def test_word_or_number_from_pdf_is_allowed(self):
        from olympiads import text_guard
        before = {'answer': ''}
        self.assertEqual(text_guard.violations(before, {'answer': 'б'}, source='5. б'), [])

    def test_lost_figure_and_broken_formula_are_rejected(self):
        from olympiads import text_guard
        fig = '[[FIGURE:ab12]]'
        self.assertTrue(text_guard.violations({'s': 'Рисунок ' + fig}, {'s': 'Рисунок'}))
        self.assertTrue(text_guard.violations({'s': 'Цена $p = 5$ и $q$'}, {'s': 'Цена $p = 5$ и q$'}))
        self.assertTrue(text_guard.violations({'s': 'Функция (а) верна'}, {'s': 'Функция (а верна'}))


class InlineMarksTests(DayMixin, TestCase):
    """Д7: варианты строками условия с «(отмечено)» — в пункты и ключ."""

    command = 'extract_inline_marks'

    def test_60034_options_become_parts_with_key(self):
        problem = self.add(LEAD_60034 + '\n\n' + OPTIONS_60034)
        out = self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, LEAD_60034)
        self.assertEqual((problem.answer, problem.problem_type), ('B', 'тест: один ответ'))
        self.assertEqual([(p[0], p[1]) for p in self.parts(problem)],
                         [('A', 'принципом выгоды;'), ('B', 'принципом платежеспособности;'),
                          ('C', 'справедливостью по горизонтали;'), ('D', 'принципом нейтральности.')])
        self.assertEqual(list(problem.parts.order_by('order').values_list('answer', flat=True)),
                         ['неверно', 'верно', 'неверно', 'неверно'])
        self.assertTrue(problem.olympiad_items.get().has_answer)
        self.assertIn('вариантов перенесено в пункты: 4', out)

    def test_same_list_twice_both_cut_marks_from_second(self):
        plain = OPTIONS_60034.replace('+', '').replace(' (отмечено)', '')
        problem = self.add(LEAD_60034 + '\n\n' + plain + '\n\n' + OPTIONS_60034
                           + '\n\nСноска.')
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, LEAD_60034 + '\n\nСноска.')
        self.assertEqual(problem.answer, 'B')
        self.assertEqual(len(self.parts(problem)), 4)

    def test_two_different_lists_are_flagged_not_changed(self):
        other = OPTIONS_60034.replace('выгоды', 'выпадов').replace('+', '').replace(' (отмечено)', '')
        statement = LEAD_60034 + '\n\n' + other + '\n\n' + OPTIONS_60034
        problem = self.add(statement)
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, statement)
        self.assertIn('варианты теста записаны в условии несколько раз',
                      problem.olympiad_items.get().quality_reasons)

    def test_existing_parts_kept_copy_with_mark_removed_links_moved(self):
        problem = self.add(LEAD_60034 + '\n\n- 1) Да\n- 2) Нет (отмечено)',
                           [('1', 'Да', None), ('2', 'Нет (отмечено)', None), ('2', 'Нет', None)])
        copy = problem.parts.order_by('order', 'id').last()
        kept = problem.parts.order_by('order', 'id')[1]
        from problems.models import Hint
        hint = Hint.objects.create(problem=problem, part=copy, text='подсказка')
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(self.parts(problem), [('1', 'Да', None), ('2', 'Нет', None)])
        self.assertEqual(problem.answer, '2')
        hint.refresh_from_db()
        self.assertEqual(hint.part_id, kept.pk)

    def test_existing_other_answer_is_flagged_not_overwritten(self):
        problem = self.add(LEAD_60034 + '\n\n' + OPTIONS_60034, answer='A')
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.answer, 'A')
        self.assertIn('ответ задачи не совпадает с отметкой',
                      problem.olympiad_items.get().quality_reasons)
        self.assertEqual(problem.parts.count(), 0)

    def test_answer_equal_to_marked_text_is_kept_key_goes_to_parts(self):
        problem = self.add('Индекс равен:', [('1', '8/3. (отмечено)', None), ('2', '3.', None)],
                           answer='8/3')
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.answer, '8/3')
        self.assertEqual(list(problem.parts.order_by('order').values_list('statement', 'answer')),
                         [('8/3.', 'верно'), ('3.', 'неверно')])

    def test_guard_rejects_and_second_run_changes_nothing(self):
        self.add(LEAD_60034 + '\n\n' + OPTIONS_60034)
        self.run_cmd('--apply')
        out = self.run_cmd('--apply')
        self.assertIn('Ключей записано: 0', out)
        self.assertIn('Позиций с новой пометкой: 0', out)
