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
