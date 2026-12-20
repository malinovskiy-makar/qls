"""Живой A/B помощника: потолок денег, журнал вне базы, отказ от некорректного сравнения.

Только подменная модель: команда без трёх ключей живой режим не включает.
"""
import json
import os
import tempfile
from decimal import Decimal

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

from catalog.management.commands.assistant_ab_pack import check_pair
from catalog.management.commands.assistant_live_ab import Ledger, StopBudget

BASE = {'side': 'A', 'sha': 'a' * 40, 'dirty': False, 'service_sha': 's1', 'model': 'glm-5.3',
        'price_in_usd_per_m': '1.40', 'price_out_usd_per_m': '4.40', 'rate_rub_per_usd': '100',
        'chains_sha': 'c', 'live': False, 'provider': 'fake'}


class PairTests(SimpleTestCase):
    def test_same_code_is_invalid(self):
        why = check_pair(BASE, dict(BASE, side='B'))
        self.assertTrue(any('один и тот же код' in w for w in why))

    def test_dirty_tree_and_other_model_are_invalid(self):
        b = dict(BASE, side='B', sha='b' * 40, service_sha='s2', dirty=True, model='glm-4.6')
        why = ' '.join(check_pair(BASE, b))
        self.assertIn('грязном', why)
        self.assertIn('model', why)

    def test_live_against_fake_is_invalid(self):
        b = dict(BASE, side='B', sha='b' * 40, service_sha='s2', live=True, provider='glm')
        self.assertTrue(check_pair(BASE, b))

    def test_valid_pair(self):
        self.assertEqual(check_pair(BASE, dict(BASE, side='B', sha='b' * 40, service_sha='s2')), [])


class LedgerTests(SimpleTestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), 'ledger.jsonl')

    def test_reservation_over_cap_stops(self):
        ledger = Ledger(self.path, 10, 'diag', 2)
        ledger.settle(ledger.reserve(Decimal('1.5'), 'A', 'C01', 1), Decimal('1.0'), True)
        with self.assertRaises(StopBudget):
            ledger.reserve(Decimal('1.5'), 'A', 'C01', 2)

    def test_failure_after_send_keeps_the_upper_estimate(self):
        ledger = Ledger(self.path, 10, 'main', 10)
        ledger.unsettled(ledger.reserve(Decimal('3'), 'B', 'C02', 1), 'timeout')
        ledger.settle(ledger.reserve(Decimal('3'), 'B', 'C02', 2), Decimal('0.5'), True)
        self.assertEqual(ledger.spent(), Decimal('3.5'))

    def test_stages_share_the_total_cap(self):
        Ledger(self.path, 5, 'diag', 5).reserve(Decimal('4'), 'A', 'C01', 1)
        with self.assertRaises(StopBudget):
            Ledger(self.path, 5, 'main', 5).reserve(Decimal('2'), 'B', 'C01', 1)


class CommandTests(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.chains = os.path.join(self.dir, 'chains.jsonl')
        with open(self.chains, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': 'C01', 'kind': 'тест', 'surface': 'card',
                                 'statement': 'Спрос Q = 10 - P. Найдите выручку при P = 4.',
                                 'turns': ['с чего начать', 'а дальше?'], 'boundaries': 'намёк',
                                 'methods': 'TR = PQ', 'must_not_reveal': '24'},
                                ensure_ascii=False) + '\n')
        self.args = ['--chains', self.chains, '--side', 'B', '--ledger',
                     os.path.join(self.dir, 'ledger.jsonl'), '--price-in', '1.40',
                     '--price-out', '4.40', '--rate', '100']

    def test_live_needs_approval_and_env(self):
        with self.assertRaises(CommandError):
            call_command('assistant_live_ab', *self.args, '--out', os.path.join(self.dir, 'o1'),
                         '--live', '--approval', 'никто')

    def test_fake_run_writes_manifest_and_ledger(self):
        out = os.path.join(self.dir, 'o2')
        call_command('assistant_live_ab', *self.args, '--out', out, '--stage', 'main')
        with open(os.path.join(out, 'manifest.json'), encoding='utf-8') as fh:
            manifest = json.load(fh)
        self.assertFalse(manifest['live'])
        self.assertEqual(manifest['provider'], 'fake')
        self.assertEqual(manifest['delivered'], 2)
        with open(os.path.join(out, 'responses.jsonl'), encoding='utf-8') as fh:
            rows = [json.loads(line) for line in fh]
        # Поля проверки в ответ и в модель не уходят.
        self.assertNotIn('24', ' '.join(r['reply'] for r in rows))
        with open(os.path.join(self.dir, 'ledger.jsonl'), encoding='utf-8') as fh:
            events = [json.loads(line)['event'] for line in fh]
        self.assertEqual(events.count('reserve'), events.count('settle'))
