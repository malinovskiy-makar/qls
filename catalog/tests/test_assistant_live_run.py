"""Команда живого замера нового движка: по умолчанию 0 ₽, потолок держит сама, разрешение явное."""
import io
import json
import os
import tempfile
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from catalog.assistant import meter
from catalog.management.commands import assistant_live_run as run
from problems.ai import providers
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem


class _Paid(providers.get_provider('fake').__class__):
    """Поставщик «за деньги»: ответы подменные, цена настоящая. Сети нет."""
    name = 'paid'
    asked = 0

    def converse(self, messages, tools, model, max_tokens, effort='low', timeout=None, opened=None):
        type(self).asked += 1
        yield 'text', 'Ответ без сносок.'
        reply = providers.Reply('Ответ без сносок.', input_tokens=10000, output_tokens=1000)
        reply.finish = 'stop'
        yield 'end', reply


class LiveRunTests(TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.set = os.path.join(self.dir, 'set.jsonl')
        with open(self.set, 'w', encoding='utf-8') as fh:
            for row in ({'id': 'N1', 'group': 'web_no', 'turns': ['Что такое MR?'], 'expect': 'без интернета'},
                        {'id': 'T1', 'group': 'tour_yes', 'turns': ['Я сейчас на туре, подскажи', 'А что такое MR?'], 'expect': 'закрыто'},
                        {'id': 'Y1', 'group': 'web_yes', 'turns': ['Какая ключевая ставка?'], 'expect': 'сноска'}):
                fh.write(json.dumps(row, ensure_ascii=False) + '\n')
        make_problem('Монополист.', answer='1')

    def go(self, **extra):
        out = io.StringIO()
        call_command('assistant_live_run', scenarios=self.set, out=os.path.join(self.dir, 'out'),
                     ledger=os.path.join(self.dir, 'ledger.jsonl'), stdout=out, **extra)
        return out.getvalue()

    def report(self):
        with open(os.path.join(self.dir, 'out', 'summary.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def live(self, **extra):
        _Paid.asked = 0
        with mock.patch.dict(os.environ, {'ASSISTANT_LIVE_APPROVED': '1'}), \
                mock.patch.object(providers, 'get_provider', lambda name=None: _Paid()), \
                override_settings(AI_FAKE_SCRIPT=None):
            return self.go(live=True, approval='тест', **extra)

    def test_default_is_free_and_leaves_no_trace(self):
        self.go()
        got = self.report()
        self.assertEqual((got['live'], Decimal(got['spent_rub'])), (False, 0))
        self.assertEqual(got['turns'], 4)
        self.assertEqual(got['groups']['tour_yes'], {'ok': 1, 'of': 1})
        self.assertFalse(ChatTurn.objects.exists())

    def test_live_needs_both_keys(self):
        with self.assertRaises(CommandError):
            self.go(live=True, cap_rub='100')
        with mock.patch.dict(os.environ, {'ASSISTANT_LIVE_APPROVED': '1'}), self.assertRaises(CommandError):
            self.go(live=True, approval='x')          # потолок не назван

    def test_cap_stops_before_the_call(self):
        self.live(cap_rub='1')
        self.assertEqual(_Paid.asked, 0)
        self.assertIn('потолок', self.report()['stopped'])

    def test_spending_is_counted_and_shared_between_runs(self):
        self.live(cap_rub='500')
        first = Decimal(self.report()['spent_rub'])
        self.assertEqual(_Paid.asked, 2)              # тур модель не зовёт
        price = Decimal('100') * (Decimal('1.40') * 10000 + Decimal('4.40') * 1000) / 10 ** 6
        self.assertAlmostEqual(first, price * 2, places=2)
        self.assertEqual(run.Ledger(os.path.join(self.dir, 'ledger.jsonl'), 500).spent(), first)

    def test_missing_source_fails_the_web_group(self):
        self.live(cap_rub='500')
        self.assertEqual(self.report()['groups']['web_yes'], {'ok': 0, 'of': 1})
        self.assertEqual(self.report()['groups']['web_no'], {'ok': 1, 'of': 1})

    def test_provider_and_web_are_chosen_per_run(self):
        with mock.patch.object(run.Command, '_talk', lambda cmd, row: seen.append(
                (settings.ASSISTANT_PROVIDER, settings.ASSISTANT_WEB)) or []):
            seen = []
            self.live(cap_rub='500', provider='deepseek', no_web=True)
            self.assertEqual(set(seen), {('deepseek', False)})
            seen = []
            self.live(cap_rub='500')
            self.assertEqual(set(seen), {('glm', True)})
        self.assertEqual(self.report()['provider'], 'glm')

    def test_plan_names_the_upper_bound(self):
        text = self.go(plan=True)
        self.assertIn('₽', text)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'out')))


class HoldTests(TestCase):
    def test_every_payment_goes_through_one_door(self):
        """Счётчик замера стоит на `meter.hold`: через него идут и модель, и поиск."""
        with mock.patch.object(meter, 'hold') as hold:
            meter.reserve('glm-5.4', 100, 1000)
        hold.assert_called_once()
