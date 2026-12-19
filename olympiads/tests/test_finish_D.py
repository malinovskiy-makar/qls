"""Добивка 31.10: данные раздела олимпиад, этапы Д6–Д9.

Задачи S4 собираются так же, как в `test_day_D` (номера не меньше
`bank_fix.S4_FIRST`). Текст 60009 — как лежит в базе площадки.
"""
from django.test import TestCase, override_settings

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

    def test_run_of_parts_cut_when_other_parts_absent(self):
        # 61270: в условии варианты 2–4, вариант 1 есть только пунктом.
        parts = [('1', 'вклад с капитализацией принесет бóльшую доходность;', None),
                 ('2', 'досрочное закрытие вклада называется пролонгацией;', None),
                 ('3', 'просрочка по кредиту не влияет на кредитную историю;', None)]
        statement = ('Выберите все верные утверждения о вкладах и кредитах:\n\n'
                     '2) досрочное закрытие вклада называется пролонгацией;\n'
                     '3) просрочка по кредиту не влияет на кредитную историю.')
        problem = self.add(statement, parts)
        self.run_cmd('--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.statement, 'Выберите все верные утверждения о вкладах и кредитах:')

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


class ReviewRulesTests(DayMixin, TestCase):
    """Д8: правила разбора «под вопросом» — снятие устаревшего, сверка с PDF, редакции, ключи."""

    command = 'review_flagged_items'

    def flag(self, problem, *reasons):
        item = problem.olympiad_items.get()
        item.quality, item.quality_reasons = 'flagged', list(reasons)
        item.save()
        return item

    def test_stale_no_key_removed_when_key_present(self):
        problem = self.add('Тест?', [('а', 'один', None), ('б', 'два', None)],
                           answer='б', problem_type='тест: один ответ')
        item = self.flag(problem, 'тест без ключа', 'числа не сверены со страницей')
        self.run_cmd('--rule', 'stale', '--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality_reasons, ['числа не сверены со страницей'])

    def test_stale_keeps_reason_when_still_true(self):
        problem = self.add('Тест?', [('а', 'один', None), ('б', 'два', None)],
                           problem_type='тест: один ответ')
        item = self.flag(problem, 'тест без ключа')
        self.run_cmd('--rule', 'stale', '--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality_reasons, ['тест без ключа'])

    def test_verify_clears_only_on_full_match_both_ways(self):
        from unittest import mock
        text = ('Фирма производит товар с издержками TC равными сумме постоянных и '
                'переменных затрат при выпуске десять штук в месяц. Найдите прибыль фирмы.')
        problem = self.add(text)
        item = self.flag(problem, 'числа не сверены со страницей')
        page = 'Задание 3.\n' + text + '\nЗадание 4. Другое.'
        with mock.patch('olympiads.pdf_text.item_text', return_value=page):
            self.run_cmd('--rule', 'verify', '--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality, 'clean')
        # На странице внутри задачи есть фраза, которой у нас нет — потеря: не снимаем.
        lost = self.add(text)
        lost_item = self.flag(lost, 'числа не сверены со страницей')
        page = text.replace('постоянных и', 'постоянных, при этом цена 7 рублей, и')
        with mock.patch('olympiads.pdf_text.item_text', return_value=page):
            self.run_cmd('--rule', 'verify', '--apply')
        lost_item.refresh_from_db()
        self.assertEqual(lost_item.quality, 'flagged')

    def test_editions_keeps_the_one_written_in_pdf(self):
        from unittest import mock
        far = 'с агентов A и D взимается налог, и средства делятся пополам между B и C'
        near = 'с агентов A и D взимается налог, и средства делятся поровну между B и C'
        problem = self.add('Условие задачи', [('3', far, None), ('3', near, None)])
        item = self.flag(problem, 'пункт с одной меткой записан дважды с разным текстом или баллами')
        with mock.patch('olympiads.pdf_text.item_text', return_value='3) ' + near + ';'):
            self.run_cmd('--rule', 'editions', '--apply')
        self.assertEqual([p[1] for p in self.parts(problem)], [near])
        item.refresh_from_db()
        self.assertEqual(item.quality, 'clean')

    def test_editions_both_or_none_in_pdf_stay_flagged(self):
        from unittest import mock
        first, second = 'цена выросла на десять процентов', 'цена выросла на двадцать процентов'
        problem = self.add('Условие', [('1', first, None), ('1', second, None)])
        self.flag(problem, 'пункт с одной меткой записан дважды с разным текстом или баллами')
        with mock.patch('olympiads.pdf_text.item_text', return_value=first + '\n' + second):
            self.run_cmd('--rule', 'editions', '--apply')
        self.assertEqual(len(self.parts(problem)), 2)

    def test_keys_written_only_with_quote_from_pdf(self):
        import json
        import os
        from unittest import mock
        problem = self.add('Номинальная стоимость облигации составляет 150 рублей. Доходность равна:',
                           [('a', '16,7%', None), ('b', '25%', None)], problem_type='тест: один ответ')
        item = self.flag(problem, 'тест без ключа')
        item.number = '5'
        item.save()
        keys = os.path.join(self.tmp.name, 'keys')
        os.makedirs(keys)
        with open(os.path.join(keys, 'answer_1.json'), 'w', encoding='utf-8') as fh:
            json.dump({'variant': 1, 'keys': {item.ref_key: {'key': ['b'], 'quote': '5. B'}}}, fh)
        answers = 'Ответы\n4. A\n5. B\n'
        with mock.patch('olympiads.flag_review.KEYS_DIR', keys), \
                mock.patch('olympiads.pdf_text.kind_files', return_value=['x.pdf']), \
                mock.patch('olympiads.pdf_text.text', return_value=answers), \
                mock.patch('olympiads.pdf_text.item_text',
                           return_value='5. Номинальная стоимость облигации составляет 150 рублей.'):
            self.run_cmd('--rule', 'keys', '--apply')
        problem.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(problem.answer, 'b')
        self.assertEqual(list(problem.parts.order_by('order').values_list('answer', flat=True)),
                         ['неверно', 'верно'])
        self.assertEqual((item.quality, item.has_answer), ('clean', True))

    def test_keys_rejected_when_quote_not_in_pdf(self):
        import json
        import os
        from unittest import mock
        problem = self.add('Номинальная стоимость облигации составляет 150 рублей. Доходность равна:',
                           [('a', '16,7%', None), ('b', '25%', None)], problem_type='тест: один ответ')
        item = self.flag(problem, 'тест без ключа')
        item.number = '5'
        item.save()
        keys = os.path.join(self.tmp.name, 'keys')
        os.makedirs(keys)
        with open(os.path.join(keys, 'answer_1.json'), 'w', encoding='utf-8') as fh:
            json.dump({'variant': 1, 'keys': {item.ref_key: {'key': ['b'], 'quote': '5. B'}}}, fh)
        with mock.patch('olympiads.flag_review.KEYS_DIR', keys), \
                mock.patch('olympiads.pdf_text.kind_files', return_value=['x.pdf']), \
                mock.patch('olympiads.pdf_text.text', return_value='Ответы\n5. A\n'), \
                mock.patch('olympiads.pdf_text.item_text',
                           return_value='5. Номинальная стоимость облигации составляет 150 рублей.'):
            self.run_cmd('--rule', 'keys', '--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.answer, '')

    def test_keys_two_row_table_checks_the_column(self):
        from olympiads import flag_review as fr

        class It:
            number = 'тест-3'
        parts = [{'label': 'а', 'statement': 'один'}, {'label': 'б', 'statement': 'два'},
                 {'label': 'в', 'statement': 'три'}]
        problem = {'problem_type': 'тест: один ответ', 'statement': 'Номинальная стоимость облигации равна'}
        pdf = 'Вопрос 1 2 3 4\nОтвет в а б а\n'
        good = {'key': ['б'], 'quote': 'Ответ в а б а', 'number_quote': 'Вопрос 1 2 3 4'}
        self.assertIsNone(fr.check_key(good, It, problem, parts, pdf, problem['statement']))
        bad = dict(good, key=['в'])
        self.assertEqual(fr.check_key(bad, It, problem, parts, pdf, problem['statement']),
                         'в колонке задания другой ключ')

    def test_solution_copy_cut_marks_go_to_key(self):
        statement = 'Почему комиссия ниже?'
        solution = ('Почему комиссия ниже?\n\n1. Надёжнее.\n2. **Нет кассира.** (отмечено)\n\n'
                    'Пояснение: кассир не участвует.')
        problem = self.add(statement, [('1', 'Надёжнее.', None), ('2', 'Нет кассира.', None)],
                           solution=solution)
        item = self.flag(problem, 'решение — копия условия с дописанным текстом')
        self.run_cmd('--rule', 'solution_copy', '--apply')
        problem.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(problem.solution, 'Пояснение: кассир не участвует.')
        self.assertEqual(problem.answer, '2')
        self.assertEqual(item.quality, 'clean')

    def test_solution_copy_with_unmatched_mark_is_kept(self):
        statement = 'Почему комиссия ниже?\n\n- Надёжнее.\n- Нет кассира.'
        solution = 'Почему комиссия ниже?\n\n- Надёжнее.\n- Нет кассира. (отмечено)'
        problem = self.add(statement, solution=solution)
        self.flag(problem, 'решение — копия условия с дописанным текстом')
        self.run_cmd('--rule', 'solution_copy', '--apply')
        problem.refresh_from_db()
        self.assertEqual(problem.solution, solution)

    def test_markup_table_separator_and_currency_dollar(self):
        statement = ('Маркетолог зарабатывает $10 в час, а ассистент - $3 в час. Найдите $x$.\n\n'
                     '| Товар | Цена |\n| А | 5 |')
        problem = self.add(statement)
        item = self.flag(problem, 'таблица под вопросом (нет разделителя)', 'непарный знак доллара в формуле')
        self.run_cmd('--rule', 'markup', '--apply')
        problem.refresh_from_db()
        item.refresh_from_db()
        self.assertIn('\\$10 в час, а ассистент - \\$3 в час. Найдите $x$.', problem.statement)
        self.assertIn('| Товар | Цена |\n|---|---|\n| А | 5 |', problem.statement)
        self.assertEqual(item.quality, 'clean')

    def test_markup_ragged_table_stays_flagged(self):
        problem = self.add('Таблица\n\n| a | b |\n| 1 | 2 | 3 |')
        item = self.flag(problem, 'таблица под вопросом (нет разделителя)')
        self.run_cmd('--rule', 'markup', '--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality, 'flagged')

    def test_stale_numeric_test_needs_no_options(self):
        problem = self.add('Сколько единиц продадут?', answer='8', problem_type='тест: числовой ответ')
        item = self.flag(problem, 'тест без вариантов')
        self.run_cmd('--rule', 'stale', '--apply')
        item.refresh_from_db()
        self.assertEqual(item.quality, 'clean')

    def test_inline_marks_copy_with_leading_mark_gives_key(self):
        problem = self.add('Какой товар облагается акцизом?',
                           [('1', 'апельсины;', None), ('2', 'бензин;', None),
                            ('3', 'соль.', None), ('2', '(отмечено) бензин;', None)])
        call = self.run_cmd
        call('--apply', command='extract_inline_marks')
        problem.refresh_from_db()
        self.assertEqual(problem.answer, '2')
        self.assertEqual(self.parts(problem), [('1', 'апельсины;', None), ('2', 'бензин;', None),
                                               ('3', 'соль.', None)])


@override_settings(OLYMPIADS_PUBLIC=True)
class SolvableTourTests(TestCase):
    """Д9: тур с позицией «под вопросом» — только PDF, без «На время» и «Без времени»."""

    @classmethod
    def setUpTestData(cls):
        from . import night_fixtures as fx
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.clean = fx.kit(cls.olymp, cls.final, '2025/26', tour='1')
        cls.flagged = fx.kit(cls.olymp, cls.final, '2025/26', tour='2')
        item = cls.flagged.items.order_by('order').first()
        item.quality, item.quality_reasons = 'flagged', ['тест без ключа']
        item.save()

    def get(self, name, *args, **params):
        from django.urls import reverse
        url = reverse(name, args=args)
        return self.client.get(url, params).content.decode()

    def test_navigator_says_which_tour_is_solvable(self):
        from olympiads import navigator
        self.assertTrue(navigator.tour_info(self.clean)['solvable'])
        self.assertFalse(navigator.tour_info(self.flagged)['solvable'])
        self.assertEqual(navigator.tour_info(self.flagged)['closed_note'], navigator.CLOSED_NOTE)

    def test_panel_has_modes_only_for_solvable_tour(self):
        from olympiads import navigator
        html = self.get('olympiads:detail', 'vs', open='c{}'.format(self.clean.pk))
        intro_clean = '/variant/{}/?mode=free'.format(self.clean.pk)
        intro_flagged = '/variant/{}/?mode=free'.format(self.flagged.pk)
        self.assertIn(intro_clean, html)
        self.assertNotIn(intro_flagged, html)
        self.assertIn(navigator.CLOSED_NOTE, html)

    def test_intro_and_start_of_flagged_tour(self):
        from django.urls import reverse
        from olympiads import navigator
        from olympiads.models import TrainingAttempt
        html = self.get('olympiads:training_intro', 'vs', self.flagged.pk)
        self.assertIn(navigator.CLOSED_NOTE, html)
        self.assertNotIn('Без таймера', html)
        self.assertIn('Без таймера', self.get('olympiads:training_intro', 'vs', self.clean.pk))
        self.client.post(reverse('olympiads:training_start', args=['vs', self.flagged.pk]), {'timer': '0'})
        self.assertFalse(TrainingAttempt.objects.filter(variant=self.flagged).exists())
        self.client.post(reverse('olympiads:training_start', args=['vs', self.clean.pk]), {'timer': '0'})
        self.assertTrue(TrainingAttempt.objects.filter(variant=self.clean).exists())


class ReleaseCommandsTests(TestCase):
    """О1, О2: команды выкатки — открыть олимпиады, поправить организатора."""

    def setUp(self):
        from . import night_fixtures as fx
        self.hidden = fx.olympiad('vernadsky', is_published=False,
                                  description='Олимпиада I уровня.\n\n⚠️ Карточка не опубликована: '
                                              'задач нет, решение — за владельцем. Сайт не открывается.')
        self.dano = fx.olympiad('dano', organizer='НИУ ВШЭ и Тинькофф Образование')

    def call(self, *args):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command(*args, stdout=out)
        return out.getvalue()

    def test_publish_dry_run_apply_repeat(self):
        self.call('publish_olympiads', 'vernadsky')
        self.hidden.refresh_from_db()
        self.assertFalse(self.hidden.is_published)
        self.call('publish_olympiads', 'vernadsky', '--apply')
        self.hidden.refresh_from_db()
        self.assertTrue(self.hidden.is_published)
        self.assertEqual(self.hidden.description, 'Олимпиада I уровня.\n\n⚠️ Сайт не открывается.')
        self.assertIn('изменено олимпиад 0', self.call('publish_olympiads', 'vernadsky', '--apply'))

    def test_publish_unknown_slug_fails_before_writing(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            self.call('publish_olympiads', 'vernadsky', 'nope', '--apply')
        self.hidden.refresh_from_db()
        self.assertFalse(self.hidden.is_published)

    def test_set_organizer(self):
        self.call('set_olympiad_organizer', 'dano', 'НИУ ВШЭ и Т-Образование')
        self.dano.refresh_from_db()
        self.assertEqual(self.dano.organizer, 'НИУ ВШЭ и Тинькофф Образование')
        self.call('set_olympiad_organizer', 'dano', 'НИУ ВШЭ и Т-Образование', '--apply')
        self.dano.refresh_from_db()
        self.assertEqual(self.dano.organizer, 'НИУ ВШЭ и Т-Образование')

    def test_source_file_has_owner_decisions(self):
        import json
        rows = {}
        with open('data/olympiads/out/olympiads.jsonl', encoding='utf-8') as fh:
            for line in fh:
                if line.strip():
                    row = json.loads(line)
                    rows[row['slug']] = row
        self.assertTrue(rows['vernadsky']['is_published'])
        self.assertNotIn('Карточка не опубликована', rows['vernadsky']['description'])
        self.assertEqual(rows['dano']['organizer'], 'НИУ ВШЭ и Т-Образование')
