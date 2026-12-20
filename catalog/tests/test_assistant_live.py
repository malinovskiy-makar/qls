"""Живой A/B помощника: потолок денег, журнал вне базы, отказ от некорректного сравнения.

Только подменная модель: команда без трёх ключей живой режим не включает.
"""
import json
import os
import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

from catalog.management.commands.assistant_ab_pack import check_pair, shown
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


class ShownTests(SimpleTestCase):
    def test_buttons_are_part_of_the_reply(self):
        # Подбор задач отвечает кнопками; без них проверяющий видел бы «Подобрал 3:».
        cell = shown({'reply': 'Подобрал 3:', 'actions': ['/catalog/problem/14/']})
        self.assertIn('/catalog/problem/14/', cell)
        self.assertEqual(shown({'reply': 'Текст', 'actions': []}), 'Текст')
        self.assertIn('нет ответа', shown({}))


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


    def test_card_keeps_one_thread_and_saves_requests(self):
        # 20.12.2026: карточка r4 не возвращала номер беседы, прогон слал второй ход
        # новой беседой, и модель видела пустую историю. Номер заводит сам прогон.
        out, req = os.path.join(self.dir, 'o3'), os.path.join(self.dir, 'req')
        reply = json.dumps({'reply': 'Посмотри, какая величина задана в условии напрямую.',
                            'evidence_ids': [], 'action_ids': [], 'clarify': None},
                           ensure_ascii=False)
        from catalog.management.commands.assistant_live_ab import Command
        sent_threads, send = [], Command._send

        def spy(cmd, client, surface, problem, text, thread):
            sent_threads.append(thread)
            return send(cmd, client, surface, problem, text, thread)

        with patch('catalog.management.commands.assistant_live_ab._fake_reply',
                   lambda blocks, text: reply), patch.object(Command, '_send', spy):
            call_command('assistant_live_ab', *self.args, '--out', out, '--stage', 'main',
                         '--save-requests', req)
        # Номер беседы есть уже в первой реплике, как у stol_task.js, и не меняется.
        self.assertIsNotNone(sent_threads[0])
        self.assertEqual(len(set(sent_threads)), 1)
        names = sorted(os.listdir(req))
        self.assertEqual(names, ['B_C01_t1_1.json', 'B_C01_t2_1.json'])
        with open(os.path.join(req, names[1]), encoding='utf-8') as fh:
            sent = json.load(fh)
        body = json.loads(sent['user_text'])
        self.assertEqual(len(body['history']), 1)
        self.assertEqual(body['history'][0][0], 'с чего начать')
        self.assertTrue(sent['system_blocks'])
        self.assertIn('последний обоснованный переход', sent['system_blocks'][1])
        self.assertNotIn('24', sent['user_text'])


class HeadroomTests(SimpleTestCase):
    """Потолок с запасом: последний вызов не начинается впритык к потолку (20.12.2026)."""

    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), 'ledger.jsonl')

    def test_call_that_fits_only_without_headroom_is_refused(self):
        ledger = Ledger(self.path, 500, 'main', 500)
        ledger.settle(ledger.reserve(Decimal('470'), 'A', 'C01', 1), Decimal('470'), True)
        # 470 + 10 = 480 < 500, но запас 25 ₽ не помещается.
        with self.assertRaises(StopBudget):
            ledger.reserve(Decimal('10'), 'B', 'C01', 1)
        ledger.reserve(Decimal('4'), 'B', 'C01', 1)

    def test_diag_stage_keeps_its_own_headroom(self):
        ledger = Ledger(self.path, 500, 'diag', 20)
        ledger.reserve(Decimal('18'), 'A', 'C01', 1)
        with self.assertRaises(StopBudget):
            ledger.reserve(Decimal('1.5'), 'A', 'C01', 2)


class NoRetriesTests(SimpleTestCase):
    """Помощник и эксперимент: клиенты SDK без собственных повторов; остальное как было."""

    def test_client_kwargs_only_inside_block(self):
        from problems.ai import providers

        self.assertEqual(providers.client_kwargs(), {})
        with providers.no_retries():
            self.assertEqual(providers.client_kwargs(), {'max_retries': 0})
        self.assertEqual(providers.client_kwargs(), {})

    def test_glm_client_gets_zero_retries_from_assistant(self):
        from unittest.mock import MagicMock, patch

        import openai

        from problems.ai import providers

        seen = []

        class Spy:
            def __init__(self, **kw):
                seen.append(kw)
                self.chat = MagicMock()
                self.chat.completions.create.return_value = MagicMock(
                    usage=None, choices=[])

        prov = providers.GLMProvider()
        with patch.object(openai, 'OpenAI', Spy), patch.object(prov, 'api_key', return_value='k'):
            prov.complete(['s'], 'u', None, 'glm-5.3', 10)
            with providers.no_retries():
                prov.complete(['s'], 'u', None, 'glm-5.3', 10)
        self.assertNotIn('max_retries', seen[0])
        self.assertEqual(seen[1]['max_retries'], 0)

    def test_assistant_wraps_model_call(self):
        import inspect

        from catalog import coach
        from catalog.assistant import service

        self.assertIn('providers.no_retries()', inspect.getsource(service._ask_model))
        self.assertIn('providers.no_retries()', inspect.getsource(coach.respond))


class ReasoningEffortTests(SimpleTestCase):
    """Глубина рассуждения по режиму помощника (решение 20.12.2026), остальное как было."""

    def _sent(self, block=None):
        from unittest.mock import MagicMock, patch

        import openai

        from problems.ai import providers

        calls = []

        class Spy:
            def __init__(self, **kw):
                self.chat = MagicMock()
                self.chat.completions.create.side_effect = (
                    lambda **k: calls.append(k) or MagicMock(usage=None, choices=[]))

        prov = providers.GLMProvider()
        with patch.object(openai, 'OpenAI', Spy), patch.object(prov, 'api_key', return_value='k'):
            if block:
                with providers.reasoning(block):
                    prov.complete(['s'], 'u', None, 'glm-5.3', 10)
            else:
                prov.complete(['s'], 'u', None, 'glm-5.3', 10)
        return calls[0]['extra_body']['reasoning_effort']

    def test_block_overrides_setting_only_inside(self):
        from django.test import override_settings

        with override_settings(AI_REASONING_EFFORT='none'):
            self.assertEqual(self._sent(), 'low')
            self.assertEqual(self._sent('high'), 'high')
            self.assertEqual(self._sent(), 'low')

    def test_assistant_modes(self):
        from catalog.assistant import service

        self.assertEqual({m: service.EFFORT.get(m, '') for m in service.MAX_TOKENS},
                         {'hint': '', 'explain': '', 'solve': '', 'check': 'high',
                          'dispute': 'high', 'plan': '', 'support': '', 'olympiad': 'high'})
