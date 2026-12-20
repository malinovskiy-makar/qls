"""Справочник помощника: сезон школы и номер бланка (ревью pr23qa 20.12.2026, «Методика»).

Карточки и словарь вымышленные, во временной папке знаний.
"""
import json
import os
import tempfile

from django.test import SimpleTestCase, override_settings

from catalog.assistant import evidence

LORE = [
    {'id': 'L1', 'title': 'Летняя экономическая школа', 'tags': 'лэш летняя школа регистрация',
     'url': 'https://example.org/lesh', 'claim': 'Смена летом.', 'mode': 'discovery_only'},
    {'id': 'L2', 'title': 'Летняя школа Олмат', 'tags': 'олмат летняя школа регистрация',
     'url': 'https://example.org/olmat', 'claim': 'Смена летом.', 'mode': 'discovery_only'},
    {'id': 'L3', 'title': 'Весенняя школа по экономике', 'tags': 'весенняя школа регистрация',
     'url': 'https://example.org/spring', 'claim': 'Весной.', 'mode': 'discovery_only'},
    {'id': 'L4', 'title': 'Региональный этап ВсОШ', 'tags': 'всош регион этап',
     'url': 'https://example.org/reg', 'claim': 'Этап.', 'mode': 'discovery_only'},
    {'id': 'L5', 'title': 'Школа Высшей пробы', 'tags': 'вп олимпиадная школа регистрация',
     'url': 'https://example.org/vpschool', 'claim': 'Школа.', 'mode': 'discovery_only'},
]
GLOSSARY = 'aliases\tmeaning\tresponse\nвариант\tНабор заданий одного уровня\t\nзакл\tЗаключительный этап\t\n'


class EvidenceBoundsTests(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        with open(os.path.join(self.dir.name, 'lore.jsonl'), 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(c, ensure_ascii=False) for c in LORE))
        with open(os.path.join(self.dir.name, 'glossary.tsv'), 'w', encoding='utf-8') as fh:
            fh.write(GLOSSARY)
        over = override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=self.dir.name)
        over.enable()
        self.addCleanup(over.disable)
        evidence._CACHE.clear()
        self.addCleanup(evidence._CACHE.clear)

    def ids(self, text):
        return [c['id'] for c in evidence.lore_cards(text, limit=3)]

    def test_spring_school_registration_skips_summer_schools(self):
        got = self.ids('Регистрация на весеннюю школу')
        self.assertIn('l:L3', got)
        self.assertNotIn('l:L1', got)
        self.assertNotIn('l:L2', got)

    def test_spring_olmat_without_spring_card_gives_no_summer_card(self):
        got = self.ids('Регистрация на весеннюю школу Олмат')
        self.assertNotIn('l:L2', got)
        self.assertNotIn('l:L1', got)

    def test_summer_still_finds_summer(self):
        self.assertIn('l:L1', self.ids('Когда регистрация в летнюю школу ЛЭШ?'))

    def test_registration_is_not_regional_stage(self):
        # «Регистрация» раньше читалась как «рег» (региональный этап ВсОШ) и отсекала ВП.
        self.assertIn('l:L5', self.ids('Когда регистрация в олимпиадную школу?'))

    def test_blank_number_is_not_glossary_word(self):
        self.assertEqual(evidence.define_lines('что это за вариант B1 у меня в МОШ?'), [])
        self.assertTrue(evidence.define_lines('вариант и закл что это?'))
