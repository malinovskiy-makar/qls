"""Факты олимпиад полями и поиск по базе знаний для нового помощника (22.12.2026)."""
import json
import tempfile
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase, TestCase, override_settings

from catalog.assistant import knowledge, library
from olympiads.models import Olympiad, OlympiadEvent, OlympiadStage, current_academic_year


class FactsTests(TestCase):
    def setUp(self):
        self.olymp = Olympiad.objects.create(name_full='Пробная олимпиада по экономике', name_short='ПробОлимп',
                                             slug='prob', is_published=True, is_placeholder=False,
                                             official_url='https://olymp.hse.ru/prob/')
        self.stage = OlympiadStage.objects.create(olympiad=self.olymp, name='Финал', order=1, duration_minutes=180)

    def event(self, year):
        return OlympiadEvent.objects.create(olympiad=self.olymp, stage=self.stage, kind='stage', academic_year=year,
                                            date_start=date(2020, 3, 1), date_status='confirmed')

    def test_current_season_goes_without_past(self):
        self.event(current_academic_year())
        self.event('2019/20')
        got = knowledge.facts('ПробОлимп')
        self.assertEqual([e['season'] for e in got['events']], [current_academic_year()])
        self.assertEqual(got['stages'][0]['duration_minutes'], 180)
        self.assertNotIn('note', got)

    def test_past_season_is_marked(self):
        self.event('2019/20')
        got = knowledge.facts('пробная олимпиада')
        self.assertEqual([e['season'] for e in got['events']], ['2019/20'])
        self.assertIn('ориентир', got['note'])

    def test_unknown_olympiad_and_no_dates(self):
        self.assertFalse(knowledge.facts('Турнир ежей')['found'])
        self.assertIn('в базе сайта нет', knowledge.facts('ПробОлимп')['note'])


class LibraryTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        rows = [{'id': 'A', 'title': 'Склейка спроса', 'method': 'Складывай количества по участкам цены', 'status': 'draft',
                 'example': 'Q1 = 10 - P, Q2 = 6 - P. При P от 6 до 10 покупает один первый, ниже 6 оба: Q = 16 - 2P.'},
                {'id': 'B', 'title': 'Налог на продавца', 'method': 'Сдвинь предложение вверх на ставку', 'status': 'draft'}]
        lore = [{'id': 'L', 'title': 'Регламент', 'claim': 'Старые правила', 'tags': 'апелляция', 'url': 'https://a.example/',
                 'mode': 'historical', 'checked': '2026-12-20'},
                {'id': 'D', 'title': 'Регламент', 'claim': 'x', 'tags': 'апелляция', 'url': 'https://b.example/', 'mode': 'disabled'}]
        for name, data in (('methods', rows), ('lore', lore), ('rules', [])):
            Path(folder.name, name + '.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in data), 'utf-8')
        over = override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=folder.name)
        over.enable()
        self.addCleanup(over.disable)

    def test_step_in_other_words_finds_the_method(self):
        got = library.search('ученик сложил цены вместо количеств на участке')
        self.assertEqual(got[0]['title'], 'Склейка спроса')
        self.assertIn('не критерий жюри', got[0]['trust'])

    def test_worked_example_goes_with_the_method_and_stays_out_of_search(self):
        self.assertIn('Q = 16 - 2P', library.search('склейка спроса двух групп')[0]['example'])
        self.assertNotIn('example', library.search('налог на продавца')[0])
        self.assertEqual(library.search('покупает один первый'), [])

    def test_olympiad_card_carries_season_and_disabled_is_hidden(self):
        got = library.search('апелляция', 'olympiad')
        self.assertEqual([(g['url'], g['trust']) for g in got if g['kind'] == 'справочник'],
                         [('https://a.example/', 'прошлый сезон')])

    def test_word_forms_are_one_root(self):
        """«Школа», «школы», «школу»: окончание короткого слова не делает его другим словом."""
        self.assertEqual(len(set(library.roots('школа школы школу школой'))), 1)
        self.assertEqual(len(set(library.roots('летняя летние летнюю'))), 1)
        self.assertEqual(library.roots('MR и MC при цене 5'), ['mr', 'mc', 'цен'])

    def test_without_folder_nothing(self):
        with override_settings(ASSISTANT_RETRIEVAL=False):
            self.assertEqual(library.search('склейка'), [])


class BookTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        rows = [{'id': 'S1', 'book': 'safronov', 'section': 'Монополия', 'title': 'Ценовая дискриминация третьей степени',
                 'pages': [131, 132], 'text': 'Монополист делит покупателей на группы и назначает каждой свою цену. ' * 60},
                {'id': 'S2', 'book': 'safronov', 'section': 'Инфляция', 'title': 'Дефлятор', 'pages': [300], 'math_broken': True,
                 'text': 'Дефлятор сравнивает номинальный выпуск с реальным.'}]
        Path(folder.name, 'books.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows), encoding='utf-8')
        over = override_settings(ASSISTANT_KNOWLEDGE_DIR=folder.name, ASSISTANT_RETRIEVAL=True)
        over.enable()
        self.addCleanup(over.disable)

    def test_piece_comes_with_its_place_and_is_cut(self):
        got, = library.book('объясни ценовую дискриминацию')
        self.assertEqual(got['where'], 'учебник Сафронова, Монополия, с. 131')
        self.assertEqual(len(got['text']), library.BOOK_MAX)
        self.assertIn('своими словами', got['trust'])

    def test_one_common_word_is_not_enough(self):
        self.assertEqual(library.book('цена билета на концерт летом'), [])

    def test_broken_formulas_are_named(self):
        self.assertIn('формулы', library.book('что такое дефлятор и номинальный выпуск')[0]['trust'])
