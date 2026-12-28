"""Критерии жюри обычным текстом: пункты с баллами без кодов «K1» (28.12.2026).

Тексты придуманы, форма записи взята из банка (ВсОШ, МОШ, «Высшая проба»).
"""
from types import SimpleNamespace

from django.test import SimpleTestCase

from olympiads import ai_check, criteria_plain


def plan(text, maximum):
    return ai_check.plan(SimpleNamespace(
        solution='Разбор.\n\n## Критерии оценивания\n' + text), maximum)


class PlainCriteriaTests(SimpleTestCase):
    def rows(self, text, maximum):
        how = plan(text, maximum)
        self.assertFalse(how['approximate'], text)
        self.assertEqual(sum(c['max'] for c in how['criteria']), how['maximum'])
        return [(c['part'], c['max'], c['text']) for c in how['criteria']], how

    def test_points_at_the_end_with_part_totals(self):
        rows, how = self.rows(
            'Схема проверки\n\nа) Максимальная оценка за пункт — **2 балла**.\n\n'
            '1. Найден спрос: $q^* = 5$ — **1 балл**.\n2. Найдена цена — **1 балл**.\n'
            '3. Нет графика — **-1 балл**.\n\n'
            'б) Всего за пункт **3 балла**, из них:\n- Вывод КПВ — **3 балла**.', 5)
        self.assertEqual(rows, [('а', 1, 'Найден спрос: $q^* = 5$'), ('а', 1, 'Найдена цена'),
                                ('б', 3, 'Вывод КПВ')])
        self.assertIn('Нет графика — -1 балл.', [r['text'] for r in how['rules']])

    def test_points_first_and_condition_goes_to_rules(self):
        rows, how = self.rows(
            '**4 балла** за верную систему. Если цена не проверена, ставится **1 балл**.\n\n'
            '**6 баллов** за расчёт прибыли.\n\nМаксимум за задание 10 баллов.', 10)
        self.assertEqual([r[1] for r in rows], [4, 6])
        self.assertTrue(any(r['text'].startswith('Если цена') for r in how['rules']))

    def test_brackets_numbered_parts_and_nested_list(self):
        rows, _ = self.rows(
            '**Пункт №1 (5 баллов)**\n\n(1) Найден труд $L = 4w$ **(2 балла)**\n\n'
            '(2) Найдена прибыль **(3 балла)**\n\n**Пункт №2 (4 балла)**\n\n'
            '1. Функция ответа — **4 балла**, из которых:\n   - первый участок — **1 балл**.\n'
            '   - второй участок — **3 балла**.', 9)
        self.assertEqual([(r[0], r[1]) for r in rows], [('1', 2), ('1', 3), ('2', 4)])
        self.assertIn('второй участок', rows[2][2])

    def test_multiplication_sign_survives(self):
        rows, _ = self.rows('Доход 100*1,05 — 2 балла\nВерный вывод — 1 балл', 3)
        self.assertEqual(rows[0][2], 'Доход 100*1,05')

    def test_sum_mismatch_stays_approximate(self):
        for text, top in (
                ('Спрос — 2 балла\nПрибыль — 2 балла', 5),
                ('а) Всего за пункт 3 балла:\n- Спрос — 2 балла\n\nб) Вывод — 2 балла', 4),
                ('По 1 баллу за каждый верный ответ. Максимум 5 баллов.', 5),
                ('Верный ответ — 20 баллов', 20)):
            self.assertTrue(plan(text, top)['approximate'], text)

    def test_without_maximum_needs_totals_of_every_part(self):
        text = ('а) Всего за пункт 2 балла:\n- Спрос — 1 балл\n- Цена — 1 балл\n\n'
                'б) Всего за пункт 1 балл:\n- Вывод — 1 балл')
        self.assertEqual(plan(text, None)['maximum'], 3)
        self.assertIsNone(criteria_plain.parse('Спрос — 1 балл\nЦена — 1 балл'))

    def test_validate_accepts_plain_codes(self):
        how = plan('Спрос — 2 балла\nПрибыль — 3 балла', 5)
        done = ai_check.validate({'summary': '', 'criteria': [
            {'code': 'K1', 'score': 2, 'verdict': 'ok', 'why': ''},
            {'code': 'K2', 'score': 1.5, 'verdict': 'part', 'why': ''}]}, how)
        self.assertEqual(done['score'], 3.5)

    def test_penalty_is_never_a_positive_point(self):
        for text in ('Спрос — 2 балла\nНет графика — -1 балл', 'Спрос — 2 балла\nНет графика → минус 1 балл'):
            self.assertTrue(plan(text, 3)['approximate'], text)
