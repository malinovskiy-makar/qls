"""Поиск помощника по смыслу: задачи-образцы и карточки базы знаний (catalog/assistant/meaning.py). Сервиса и модели нет."""
import json
import os
import tempfile
from unittest import mock

import numpy as np
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from catalog import search_client
from catalog.assistant import analogues, library, meaning
from catalog.management.commands import assistant_vectors
from problems.embedding_config import EMBEDDING_DIM
from problems.tests.factories import make_problem

SOLUTION = 'Прибыль максимальна там, где предельная выручка равна предельным издержкам; проверяем край и закрытие. ' * 4


def axis(n, other=None, part=0.0):
    """Вектор вдоль одной оси, при желании с долей второй."""
    row = np.zeros(EMBEDDING_DIM, dtype=np.float32)
    row[n] = 5.0
    if other is not None:
        row[other] = 5.0 * part
    return row


def encoded(rule):
    """Подмена сервиса: `rule(текст)` → вектор или исключение."""
    def one(text):
        got = rule(text)
        if isinstance(got, Exception):
            raise got
        return got
    return mock.patch.object(search_client, 'encode_one', side_effect=one)


@override_settings(ASSISTANT_ANALOGUES=True, ASSISTANT_MEANING=True)
class ProblemsByMeaningTests(TestCase):
    TEXT = 'Единственный работодатель в городе выбирает, сколько людей нанять, если каждому следующему надо платить больше.'

    def setUp(self):
        cache.clear()
        self.addCleanup(analogues._STATE.update, index=None, built=0.0, busy=False)
        self.near = make_problem('Монопсония на рынке труда: найдите занятость.', answer='1', solution=SOLUTION)
        self.far = make_problem('Две страны торгуют сукном, найдите общую КПВ.', answer='1', solution=SOLUTION)
        for problem, vector in ((self.near, axis(0)), (self.far, axis(1))):
            type(problem).objects.filter(pk=problem.pk).update(embedding=vector.tobytes())
        make_problem('Задача без вектора о ценах.', answer='1', solution=SOLUTION)
        analogues.index(wait=True)

    def found(self):
        return [p.pk for p, _ in analogues.find(self.TEXT)]

    def test_other_words_same_meaning(self):
        with encoded(lambda text: axis(0, 1, 0.3)):
            self.assertEqual(self.found(), [self.near.pk])      # вторая задача ниже порога

    def test_without_the_service_words_still_work(self):
        with encoded(lambda text: search_client.SearchServiceUnavailable('нет')):
            self.assertEqual(self.found(), [])
            self.assertEqual([p.pk for p, _ in analogues.find('Две страны торгуют сукном, найдите общую КПВ.')], [self.far.pk])

    def test_open_task_uses_its_own_vector(self):
        mine = make_problem('Город и завод.', answer='1')
        mine.embedding = axis(0).tobytes()
        with encoded(lambda text: AssertionError('сервис не нужен')):
            self.assertEqual([p.pk for p, _ in analogues.find('', mine)], [self.near.pk])


class CardsByMeaningTests(TestCase):
    CARDS = [{'id': 'M1', 'title': 'Монопсония', 'method': 'Приравняй MRP и MRC', 'probe': 'Кто нанимает?'},
             {'id': 'M2', 'title': 'Общая КПВ', 'method': 'Складывай по альтернативным издержкам', 'probe': 'Чьи издержки ниже?'},
             {'id': 'M3', 'title': 'Выключенная', 'method': 'Не показывать', 'mode': 'disabled'}]

    def setUp(self):
        cache.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        over = override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_MEANING=True, ASSISTANT_KNOWLEDGE_DIR=self.folder)
        over.enable()
        self.addCleanup(over.disable)
        self.write(self.CARDS)
        self.counted = []

    def write(self, cards):
        with open(os.path.join(self.folder, 'methods.jsonl'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(c, ensure_ascii=False) for c in cards))

    def build(self):
        def encode(texts):
            self.counted += texts
            return np.stack([axis(0 if 'Монопсония' in t else 1) for t in texts])
        with mock.patch.object(assistant_vectors, 'encoder', return_value=encode):
            call_command('assistant_vectors', '--dir', self.folder, stdout=mock.Mock())

    def titles(self, text='завод один нанимает весь город'):
        return [c['title'] for c in library.search(text) if c['kind'] == 'приём']

    def test_card_is_found_by_meaning(self):
        with encoded(lambda text: axis(0)):
            self.assertEqual(self.titles(), [])
            self.build()
            self.assertEqual(self.titles(), ['Монопсония'])
        self.assertEqual(len(self.counted), 2)                  # выключенную карточку не считаем

    def test_only_changed_cards_are_counted_again(self):
        self.build()
        self.counted.clear()
        self.write([dict(self.CARDS[0], method='Приравняй MRP и MRC, проверь край'), self.CARDS[1]])
        self.build()
        self.assertEqual(len(self.counted), 1)

    def test_changed_card_does_not_use_the_old_vector(self):
        self.build()
        self.write([dict(self.CARDS[0], title='Совсем другое', method='Другой текст', probe='')])
        os.utime(os.path.join(self.folder, 'methods.jsonl'), (1, 1))
        with encoded(lambda text: axis(0)):
            self.assertEqual(self.titles(), [])

    def test_broken_file_and_switched_off_flag(self):
        self.build()
        with encoded(lambda text: axis(0)), override_settings(ASSISTANT_MEANING=False):
            self.assertEqual(self.titles(), [])
        with open(os.path.join(self.folder, 'vectors.json'), 'w') as fh:
            fh.write('{')
        with encoded(lambda text: axis(0)):
            self.assertEqual(self.titles(), [])

    def test_both_lists_beat_one(self):
        self.assertEqual(meaning.blend(['a', 'b', 'c'], ['b', 'd'])[0], 'b')
        self.assertEqual(meaning.blend(['a'], []), ['a'])
