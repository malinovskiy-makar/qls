"""Правила жюри из закрытой папки знаний: к вопросу «снимут ли баллы» и к проверке работы (28.12.2026)."""
import json
import tempfile
from pathlib import Path

from django.test import override_settings

from catalog.assistant.tools import _GRADED

from .test_assistant_agent import _Agent

RULES = [
    {'id': 'J1', 'olymp': 'ВсОШ', 'stage': 'региональный', 'seasons': '2025/26', 'core': 1, 'page': 4, 'checked': '2026-12-28',
     'rule': 'Арифметическая ошибка снимает 1 балл, следствия не штрафуются, если ход верен.',
     'source_url': 'https://iloveeconomics.ru/rules.pdf', 'asks': ['снимут ли баллы за арифметическую ошибку']},
    {'id': 'J2', 'olymp': 'ВсОШ', 'stage': 'региональный', 'seasons': '2025/26', 'page': 5, 'checked': '2026-12-28',
     'rule': 'График без подписей осей не оценивается.', 'source_url': 'https://iloveeconomics.ru/rules.pdf',
     'asks': ['обязательно ли подписывать оси на графике']},
    {'id': 'J3', 'olymp': 'Высшая проба', 'stage': 'заключительный', 'seasons': '2026/27', 'core': 1, 'page': 2, 'checked': '2026-12-28',
     'rule': 'Ответ без решения получает 0 баллов.', 'source_url': 'https://olymp.hse.ru/rules.pdf',
     'asks': ['засчитают ли ответ без решения']},
    {'id': 'J4', 'olymp': 'Миссия выполнима', 'seasons': '2025/26', 'core': 1, 'page': 1, 'checked': '2026-12-28',
     'rule': 'Ошибка в счёте даёт 0 баллов.', 'source_url': 'https://www.fa.ru/rules.pdf', 'asks': ['снимут ли баллы за ошибку в счёте']},
]


class JuryRulesTests(_Agent):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Path(folder.name, 'jury_rules.jsonl').write_text(
            ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in RULES), encoding='utf-8')
        over = override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder.name)
        over.enable()
        self.addCleanup(over.disable)

    def rules(self, text, reply='Понял.'):
        self.out = self.done(self.ask(text, [reply]))
        return self.state().get('jury_rules') or {'found': [], 'use': ''}

    def test_grading_question_is_answered_with_a_source(self):
        got = self.rules('снимут ли баллы за арифметическую ошибку на всеросе?', 'Обычно снимают 1 балл [1].')
        self.assertEqual([(r['rule'], r['source']) for r in got['found']], [(RULES[0]['rule'], 1)])
        self.assertEqual([s['url'] for s in self.out['sources']], [RULES[0]['source_url']])
        self.assertIn('1 балл', self.out['reply'])
        self.assertNotIn('не названа', got['use'])

    def test_other_olympiad_does_not_borrow_rules(self):
        self.assertEqual([r['olympiad'] for r in self.rules('засчитают ли ответ без решения на высшей пробе?')['found']], ['Высшая проба'])
        self.assertEqual([r['olympiad'] for r in self.rules('снимут ли баллы за ошибку в счёте на Миссии выполнима?')['found']], ['Миссия выполнима'])
        self.assertEqual(self.rules('снимут ли баллы за арифметическую ошибку на мош?')['found'], [])

    def test_unnamed_olympiad_is_said_aloud(self):
        self.assertIn('ВсОШ', self.rules('обязательно ли подписывать оси на графике? снимут балл?')['use'])

    def test_check_takes_main_rules_without_footnotes(self):
        got = self.rules('Проверь моё решение: спрос Q = 100 - P, MR = 100 - 2P, MC = 20, значит P = 40.')
        self.assertEqual([r['rule'] for r in got['found']], [RULES[0]['rule']])
        self.assertNotIn('source', got['found'][0])
        self.assertFalse(self.out['sources'])

    def test_ordinary_question_takes_no_rules(self):
        for text in ('Объясни, почему MR ниже спроса у монополиста', 'Почему снимают квартиры дороже?', 'Реши: Q = 100 - P, MC = 20'):
            self.assertEqual(self.rules(text)['found'], [], text)

    def test_words_of_grading(self):
        for text in ('за что снимают баллы', 'нужно ли рисовать график', 'засчитают другой способ?', 'что пишут в критериях',
                     'балл снимут если забыл единицы', 'сколько стоит ошибка в знаке'):
            self.assertTrue(_GRADED.search(text), text)
        for text in ('можно ли снизить налог', 'балл по химии', 'снимает ли фирма офис', 'нужно ли фирме закрыться'):
            self.assertFalse(_GRADED.search(text), text)
