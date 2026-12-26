"""Калькулятор помощника: корни в записи ученика (выпуск 2, 22.12.2026).

До правки знак корня выпадал из разбора: «√(4+5)=3» превращалось в «(4+5)=3» и отвергалось,
а «√25−3=22» читалось как «25−3=22» и подтверждалось.
"""
from fractions import Fraction

from django.test import SimpleTestCase

from catalog.assistant import calc


class RootFactsTests(SimpleTestCase):
    def test_true_root_is_confirmed(self):
        self.assertEqual(calc.facts('√(4+5)=3'), ['сервер проверил: √(4+5) = 3 верно'])

    def test_false_root_is_rejected_with_the_real_value(self):
        self.assertEqual(calc.facts('√25−3=22'),
                         ['сервер проверил: неверно: √25-3 = 2, а не 22'])

    def test_irrational_root_gives_no_verdict(self):
        """Точного значения нет: молчим, а не сравниваем с округлением ученика."""
        self.assertEqual(calc.facts('√2 = 1,41'), [])

    def test_unknown_function_does_not_lose_its_name(self):
        """«ln(4+5)=3» нельзя проверять как «(4+5)=3»."""
        self.assertEqual(calc.facts('ln(4+5)=3'), [])


class EvaluateTests(SimpleTestCase):
    def test_roots_powers_and_latex(self):
        for text, want in (('√16', 4), ('sqrt(9)+1', 4), (r'\sqrt{4+5}', 3), (r'\frac{1}{2}+\frac{1}{3}', Fraction(5, 6)),
                           (r'2\cdot 3^2', 18), ('√(1/4)', Fraction(1, 2)), ('2√9', 6)):
            with self.subTest(text):
                self.assertEqual(calc.evaluate(text), want)

    def test_root_of_negative_or_irrational_is_refused(self):
        for text in ('√(0-4)', '√2'):
            with self.subTest(text), self.assertRaises(calc.CalcError):
                calc.evaluate(text)
