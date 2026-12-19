"""PLAIN-текст задачи: переносы строк не рвут многострочную формулу (19.12.2026).

Задача 30027 «Полный ответ, тигры, эпсилон» показывала сырой LaTeX: `linebreaksbr`
ставил `<br>` внутрь `$$\\begin{align*} … $$`, и KaTeX не находил целой формулы.
"""
from django.test import SimpleTestCase

from catalog.templatetags.catalog_filters import math_linebreaksbr

ALIGN = (
    'Найдите мэтчинги:\n$$\n\\begin{align*}\nP(m_1)&=w_3 \\\\\nP(m_2)&=w_1\n'
    '\\end{align*}\n$$\nКонец <b>.'
)


class MathLinebreaksTests(SimpleTestCase):
    def test_no_br_inside_display_math(self):
        html = math_linebreaksbr(ALIGN)
        start, end = html.index('$$'), html.rindex('$$')
        self.assertNotIn('<br>', html[start:end])
        self.assertIn('\\begin{align*}', html)

    def test_br_outside_math_and_escaping(self):
        html = math_linebreaksbr(ALIGN)
        self.assertIn('Найдите мэтчинги:<br>$$', html)
        self.assertIn('$$<br>Конец &lt;b&gt;.', html)
        self.assertIn('&amp;=w_3', html)

    def test_inline_math_and_currency_unchanged(self):
        self.assertEqual(math_linebreaksbr('a\n$x<y$ и \\$5'), 'a<br>$x&lt;y$ и \\$5')

    def test_none_and_empty(self):
        self.assertEqual(math_linebreaksbr(None), '')
        self.assertEqual(math_linebreaksbr(''), '')
