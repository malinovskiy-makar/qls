"""Поиск задач для доски `/board/` (docs/BOARD.md, «Задача из каталога»).

Сторожит главное: выдача доски — ещё одна публичная выдача, и шлюз качества
держит в ней так же, как в каталоге (catalog/CLAUDE.md).
"""
from unittest import mock

from django.test import TestCase

from catalog import rerank
from problems.models import Problem
from problems.tests.factories import make_problem, make_topic

URL = '/catalog/api/board-search/'


class BoardSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        topic = make_topic('Монополия', is_canonical=True)
        cls.ok = make_problem('Монополист с функцией спроса Q = 100 − P.', topic=topic,
                              title='Монополист и налог', difficulty=3)
        cls.test = make_problem('Монополист выбирает выпуск. Выберите верное.',
                                problem_type='тест: один ответ')
        cls.flagged = make_problem('Монополист скрытый шлюзом.', flagged=True)
        cls.pending = make_problem('Монополист без ревью.', hidden_pending_review=True)
        cls.draft = make_problem('Монополист черновик.', status=Problem.Status.DRAFT)
        cls.broken = make_problem('Монополист битый.',
                                  content_status=Problem.ContentStatus.NEEDS_FIX)

    def setUp(self):
        # Корпус умного поиска живёт в памяти процесса: чужой тест мог собрать свой.
        rerank.invalidate_corpus()
        self.addCleanup(rerank.invalidate_corpus)

    def ids(self, query):
        response = self.client.get(URL, {'q': query})
        self.assertEqual(response.status_code, 200)
        return [row['id'] for row in response.json()['results']]

    def test_words_find_only_visible(self):
        found = self.ids('монополист')
        self.assertIn(self.ok.pk, found)
        self.assertIn(self.test.pk, found)
        for hidden in (self.flagged, self.pending, self.draft, self.broken):
            self.assertNotIn(hidden.pk, found)

    def test_word_forms_are_found(self):
        # Прежний поиск искал подстроку: «монополистами» не находило «монополист».
        self.assertIn(self.ok.pk, self.ids('монополистами и налогами'))

    def test_falls_back_to_words_when_smart_search_breaks(self):
        with mock.patch('catalog.rerank.get_corpus', side_effect=RuntimeError('нет корпуса')):
            self.assertIn(self.ok.pk, self.ids('монополист'))

    def test_row_shape(self):
        rows = self.client.get(URL, {'q': '#%d' % self.ok.pk}).json()['results']
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['title'], 'Монополист и налог')
        self.assertEqual(row['difficulty'], 3)
        self.assertEqual(row['topics'], ['Монополия'])
        self.assertFalse(row['is_test'])
        # Строка списка — не полный текст: ответа и решения в ней нет.
        self.assertEqual(set(row), {'id', 'title', 'snippet', 'difficulty', 'topics', 'is_test'})

    def test_number_query_respects_gate(self):
        self.assertEqual(self.ids(str(self.test.pk)), [self.test.pk])
        for hidden in (self.flagged, self.pending, self.draft, self.broken):
            self.assertEqual(self.ids('#%d' % hidden.pk), [])

    def test_snippet_is_cut(self):
        long = make_problem('Слово ' * 100)
        row = self.client.get(URL, {'q': str(long.pk)}).json()['results'][0]
        self.assertLessEqual(len(row['snippet']), 161)
        self.assertTrue(row['snippet'].endswith('…'))

    def test_empty_query_is_400(self):
        self.assertEqual(self.client.get(URL).status_code, 400)
        self.assertEqual(self.client.get(URL, {'q': '   '}).status_code, 400)

    def test_problem_api_says_test_or_not(self):
        self.assertTrue(self.client.get('/catalog/api/problem/%d/' % self.test.pk).json()['is_test'])
        self.assertFalse(self.client.get('/catalog/api/problem/%d/' % self.ok.pk).json()['is_test'])

    def test_search_sets_csrf_cookie(self):
        # Доска шлёт проверку теста POST-ом; страницу доски отдаёт не Django.
        response = self.client.get(URL, {'q': 'монополист'})
        self.assertIn('csrftoken', response.cookies)


class BoardHomeworkTests(TestCase):
    """Домашка по уроку: четыре места, только видимое, без задач с доски."""

    @classmethod
    def setUpTestData(cls):
        mono = make_topic('Монополия', is_canonical=True)
        gdp = make_topic('ВВП', is_canonical=True)
        cls.lesson = make_problem('Задача урока.', topic=mono, difficulty=3)
        cls.twin = make_problem('Похожая.', topic=mono, difficulty=3)
        cls.other = make_problem('Похожая из другой темы.', topic=gdp, difficulty=2)
        cls.hard = make_problem('Сложнее.', topic=mono, difficulty=5)
        cls.easy = make_problem('Повторение.', topic=mono, difficulty=2)
        cls.hidden = make_problem('Скрытая.', topic=mono, difficulty=5, flagged=True)
        cls.lesson.similar_problems.add(cls.twin, cls.other, cls.hidden)

    def slots(self, **query):
        response = self.client.get('/catalog/api/board-homework/', query)
        self.assertEqual(response.status_code, 200)
        return {s['kind']: [row['id'] for row in s['candidates']] for s in response.json()['slots']}

    def test_four_slots(self):
        got = self.slots(ids=str(self.lesson.pk), wrong=str(self.lesson.pk))
        self.assertEqual(list(got), ['mistake', 'transfer', 'harder', 'repeat'])
        self.assertCountEqual(got['mistake'], [self.twin.pk, self.other.pk])
        self.assertEqual(got['transfer'], [self.other.pk])
        self.assertEqual(got['harder'], [self.hard.pk])
        self.assertIn(self.easy.pk, got['repeat'])
        everything = sum(got.values(), [])
        self.assertNotIn(self.hidden.pk, everything)
        self.assertNotIn(self.lesson.pk, everything)

    def test_no_visible_problems_is_400(self):
        response = self.client.get('/catalog/api/board-homework/', {'ids': str(self.hidden.pk)})
        self.assertEqual(response.status_code, 400)
