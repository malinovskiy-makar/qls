# -*- coding: utf-8 -*-
"""Новый вид раздела (OLYMPIADS_V2, 19.12.2026): подготовка экрана результата и календаря.

Чистые функции `olympiads.design` — без базы: строки результата, части,
фраза про проходной, сноска под проходными, буквы вариантов теста.
"""
from django.test import SimpleTestCase

from olympiads import design


class AnswerLettersTests(SimpleTestCase):
    def test_значения_вариантов_становятся_буквами(self):
        options = [{'value': 'а'}, {'value': 'б'}, {'value': 'в'}, {'value': 'г'}]
        self.assertEqual(design._answer_letters('б, г', options), 'Б, Г')

    def test_чужое_значение_остаётся_как_есть(self):
        self.assertEqual(design._answer_letters('1200', []), '1200')

    def test_пусто_пусто(self):
        self.assertEqual(design._answer_letters('', [{'value': '1'}]), '')


class ResultPartsTests(SimpleTestCase):
    def rows(self, *items):
        return [{'number': i, 'number_label': n, 'score': s, 'max_score': m}
                for i, (n, s, m) in enumerate(items, 1)]

    def test_части_по_номеру_до_точки(self):
        parts = design.result_parts(self.rows(('1.1', 2, 2), ('1.2', 0, 2), ('2.1', 1, 3)))
        self.assertEqual([(p['title'], p['score'], p['max']) for p in parts],
                         [('Часть 1', 2.0, 4.0), ('Часть 2', 1.0, 3.0)])

    def test_номера_без_частей_карточек_нет(self):
        self.assertEqual(design.result_parts(self.rows(('1', 1, 1), ('2', 0, 1))), [])

    def test_одна_часть_карточек_нет(self):
        self.assertEqual(design.result_parts(self.rows(('1.1', 1, 1), ('1.2', 0, 1))), [])


class ScoreNoteTests(SimpleTestCase):
    res2 = {'pct': 39, 'pass': {'pct': 78, 'year': 2026, 'value': 78, 'max': 100}}

    def test_сколько_не_хватило_в_баллах_текущей_шкалы(self):
        note = design.score_note(self.res2, 39, 100, [], False)
        self.assertIn('не хватило 39 баллов', note)

    def test_проверяется_одна_задача(self):
        note = design.score_note(self.res2, 39, 100, ['4.2'], True)
        self.assertIn('Задача 4.2 ещё проверяется.', note)

    def test_выше_проходного(self):
        note = design.score_note({'pct': 80, 'pass': self.res2['pass']}, 80, 100, [], True)
        self.assertIn('не ниже проходного', note)

    def test_без_проходного_только_про_ИИ(self):
        self.assertEqual(design.score_note({'pct': 10}, 10, 100, [], True),
                         'Развёрнутые решения проверил ИИ по критериям жюри.')

    def test_нет_разделителя_точка_посередине(self):
        self.assertNotIn('·', design.score_note(self.res2, 39, 100, ['4.2', '4.3'], True))


class PassTextsTests(SimpleTestCase):
    bars = [{'year': 2022, 'pct': 66, 'v': 132, 'max': 200},
            {'year': 2023, 'pct': 85, 'v': 170, 'max': 200},
            {'year': 2024, 'pct': 85, 'v': 85, 'max': 100}]

    def test_сноска_называет_смену_шкалы_по_данным(self):
        note = design.pass_note([{'bars': self.bars}])
        self.assertEqual(note, 'Высота столбца показывает долю от максимума. '
                               'По 2023 год этап оценивали из 200 баллов, с 2024 года из 100.')

    def test_шкала_не_менялась_одна_фраза(self):
        note = design.pass_note([{'bars': self.bars[2:]}])
        self.assertEqual(note, 'Высота столбца показывает долю от максимума.')

    def test_фраза_про_годы_прохода(self):
        text = design.pass_verdict({'pct': 70, 'bars': self.bars})
        self.assertTrue(text.startswith('С таким результатом вы прошли бы на заключительный в 2022 году.'))
        self.assertIn('В 2024 проходной был 85 из 100.', text)


class TextDayTests(SimpleTestCase):
    def test_число_в_ориентире_без_месяца_словом(self):
        """«Предварительно 14.02.2027» (МОШ): месяца словом нет, а дата есть — не теряем."""
        import datetime
        self.assertEqual(design._text_day('Предварительно 14.02.2027'),
                         (datetime.date(2027, 2, 14), False))
        self.assertEqual(design._text_day('заявки до 22.01.2027')[1], True)
