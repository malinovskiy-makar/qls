"""R9: готовность папки знаний, слияние с добавкой, приоритет тега, пункт в намёке."""
import io
import json
import os
import tempfile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from catalog.assistant import evidence
from catalog.tests.test_assistant import _Base


def _write(folder, name, rows):
    with open(os.path.join(folder, name), 'w', encoding='utf-8') as fh:
        if name.endswith('.tsv'):
            fh.write('\n'.join('\t'.join(r) for r in rows) + '\n')
        else:
            fh.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n')


class KnowledgeStatusTests(SimpleTestCase):
    def test_empty_folder_is_not_ready(self):
        with override_settings(ASSISTANT_RETRIEVAL=True):
            state = evidence.status(tempfile.mkdtemp())
        self.assertFalse(state['ready'])
        self.assertEqual(state['version'], '')

    def test_folder_with_methods_has_version_and_counts(self):
        d = tempfile.mkdtemp()
        _write(d, 'methods.jsonl', [{'id': 'M1', 'signals': 'спрос', 'probe': '?'}])
        _write(d, 'glossary.tsv', [['aliases', 'meaning', 'response'], ['рег', 'региональный этап', '']])
        with override_settings(ASSISTANT_RETRIEVAL=True):
            state = evidence.status(d)
        self.assertTrue(state['ready'])
        self.assertEqual(state['counts'], {'methods.jsonl': 1, 'lore.jsonl': 0, 'glossary.tsv': 1})
        self.assertEqual(len(state['version']), 12)


class TagPriorityTests(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        _write(self.dir, 'methods.jsonl', [
            {'id': 'A', 'signals': 'издержк', 'probe': 'a', 'tag_id': 1},
            {'id': 'B', 'signals': 'издержк', 'probe': 'b', 'tag_id': 2},
            {'id': 'C', 'signals': 'издержк', 'probe': 'c'}])
        over = override_settings(ASSISTANT_RETRIEVAL=True, ASSISTANT_KNOWLEDGE_DIR=self.dir)
        over.enable()
        self.addCleanup(over.disable)
        evidence._CACHE.clear()

    def ids(self, **kw):
        return [e['id'] for e in evidence.methods_for('', 'hint', message='издержки', limit=2, **kw)]

    def test_problem_tag_goes_first_but_adds_nothing(self):
        self.assertEqual(self.ids(), ['m:A', 'm:B'])
        self.assertEqual(self.ids(tag_ids=[2]), ['m:B', 'm:A'])
        # Тег без сигнала в реплике карточку не добавляет.
        self.assertEqual([e['id'] for e in evidence.methods_for('', 'hint', message='спрос',
                                                               tag_ids=[2])], [])

    def test_hint_gets_probe_not_the_method(self):
        card = evidence.methods_for('', 'hint', message='издержки')[0]
        self.assertNotIn('method', card)
        self.assertNotIn('proof', card)


class MergeTests(SimpleTestCase):
    def test_merge_keeps_base_and_reports_conflicts(self):
        base, add, out = tempfile.mkdtemp(), tempfile.mkdtemp(), tempfile.mkdtemp()
        _write(base, 'methods.jsonl', [{'id': 'M1', 'probe': 'старый'}])
        _write(base, 'lore.jsonl', [{'id': 'L1', 'url': 'https://olimpiada.ru/a'}])
        _write(base, 'glossary.tsv', [['aliases', 'meaning', 'response'], ['рег', 'региональный этап', '']])
        _write(add, 'methods.jsonl', [{'id': 'M1', 'probe': 'другой'}, {'id': 'R9_1', 'probe': 'новый'}])
        _write(add, 'lore.jsonl', [{'id': 'R9_L', 'url': 'https://olimpiada.ru/a#page=2'},
                                   {'id': 'R9_M', 'url': 'https://olimpiada.ru/b'}])
        _write(add, 'glossary.tsv', [['aliases', 'meaning', 'response'], ['Рег', 'регистрация', ''],
                                     ['вышка', 'НИУ ВШЭ', '']])
        before = open(os.path.join(base, 'methods.jsonl'), encoding='utf-8').read()
        call_command('assistant_kb_merge', '--base', base, '--add', add, '--out', out + '/m',
                     stdout=io.StringIO())
        self.assertEqual(open(os.path.join(base, 'methods.jsonl'), encoding='utf-8').read(), before)
        methods = [json.loads(x) for x in open(out + '/m/methods.jsonl', encoding='utf-8')]
        self.assertEqual([m['id'] for m in methods], ['M1', 'R9_1'])
        self.assertEqual(methods[0]['probe'], 'старый')
        lore = [json.loads(x)['id'] for x in open(out + '/m/lore.jsonl', encoding='utf-8')]
        self.assertEqual(lore, ['L1', 'R9_M'])
        glossary = open(out + '/m/glossary.tsv', encoding='utf-8').read()
        self.assertIn('вышка', glossary)
        self.assertNotIn('регистрация', glossary)
        why = [json.loads(x)['why'] for x in open(out + '/m/conflicts.jsonl', encoding='utf-8')]
        self.assertEqual(len(why), 3)
        with self.assertRaises(CommandError):
            call_command('assistant_kb_merge', '--base', base, '--add', add, '--out', base)


class HintPartTests(_Base):
    def test_hint_about_one_part_does_not_send_the_neighbour(self):
        self.problem.parts.create(label='а', statement='Найдите равновесие.', answer='45')
        self.problem.parts.create(label='б', statement='Найдите потери.', answer='25')
        self.card('Пункт б): подскажи, с чего начать', mode='hint')
        self.assertEqual(self.last_payload()['context']['parts'], [['б', 'Найдите потери.']])
        self.card('подскажи, с чего начать', mode='hint')
        self.assertEqual(len(self.last_payload()['context']['parts']), 2)
        self.assert_no_canary()
