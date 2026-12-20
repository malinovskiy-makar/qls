"""Чтение фрагмента через GLM-4.6V-Flash, безопасный калькулятор и выбор модели (20.12.2026).

Сети нет: транспорт поставщика (`fragment.Glm.send`) подменён, текстовую модель
подменяет `fake` из `_Base`. Картинки синтетические, рисует Pillow.
"""
import base64
import io
import json
import sys
import types
from fractions import Fraction
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from catalog.assistant import calc, fragment, prompts, service
from catalog.tests.test_assistant_staff_modes import _FragmentBase, png
from problems.models import AiUsageLog, AssistantReservation
from problems.models_platform import ChatTurn


class CalcTests(SimpleTestCase):
    def test_exact_fractions_decimals_percent_power(self):
        self.assertEqual(calc.evaluate('1/3 + 1/6'), Fraction(1, 2))
        self.assertEqual(calc.evaluate('2,5 * 4'), 10)
        self.assertEqual(calc.evaluate('150 * 20%'), 30)
        self.assertEqual(calc.evaluate('(100 − 2·30)^2'), 1600)
        self.assertEqual(calc.evaluate('2^-2'), Fraction(1, 4))
        self.assertEqual(calc.evaluate('2(3+1)'), 8)
        self.assertEqual(calc.evaluate('120:4'), 30)
        self.assertEqual(calc.evaluate('-3 + 5'), 2)

    def test_equality(self):
        self.assertTrue(calc.check_equality('120/4 = 30')['ok'])
        r = calc.check_equality('120/4 = 40')
        self.assertFalse(r['ok'])
        self.assertEqual(r['left_value'], 30)

    def test_solve_linear_and_quadratic(self):
        self.assertEqual(calc.solve('100 − 2P = 4P')['roots'], [Fraction(50, 3)])
        self.assertEqual(calc.solve('x^2 - 5x + 6 = 0')['roots'], [2, 3])
        r = calc.solve('x^2 = 2')
        self.assertFalse(r['exact'])
        self.assertAlmostEqual(r['roots'][1], 2 ** 0.5)
        self.assertEqual(calc.solve('x^2 + 1 = 0')['kind'], 'none')
        self.assertEqual(calc.solve('x + 1 = x + 1')['kind'], 'any')
        with self.assertRaises(calc.CalcError):
            calc.solve('x^3 = 8')
        with self.assertRaises(calc.CalcError):
            calc.solve('Q = 100 - 2P')  # две неизвестные

    def test_garbage_and_limits_are_refused(self):
        bad = ['__import__("os").system("ls")', 'os.system(1)', "open('x')", 'lambda: 1',
               'max(1, 2)', 'sqrt(4)', '2^11', '2^(1/2)', '10^13', '1000000000001',
               '1/0', 'x/x', '1 +', '(1', '', '1' + '+1' * 100, '(' * 25 + '1' + ')' * 25,
               '9999999^2', 'привет']
        for text in bad:
            with self.subTest(text=text[:30]):
                with self.assertRaises(calc.CalcError):
                    calc.evaluate(text)

    def test_long_expression_refused_before_parsing(self):
        with self.assertRaises(calc.CalcError) as cm:
            calc.evaluate('1+' * 100 + '1')
        self.assertIn('длинное', str(cm.exception))

    def test_facts_right_and_wrong(self):
        self.assertEqual(calc.facts('120/4 = 30'), ['сервер проверил: 120/4 = 30 верно'])
        self.assertEqual(calc.facts('Проверь: 120/4 = 40'),
                         ['сервер проверил: неверно: 120/4 = 30, а не 40'])

    def test_facts_substitute_only_student_values(self):
        ok = calc.facts('Q = 100 − 2P, P = 30 ⇒ Q = 40')
        self.assertEqual(len(ok), 1)
        self.assertIn('при P = 30, Q = 40', ok[0])
        self.assertIn('верно', ok[0])
        bad = calc.facts('Q = 100 − 2P, P = 30 ⇒ Q = 50')
        self.assertIn('неверно', bad[0])

    def test_facts_never_solve_what_student_did_not_write(self):
        # Уравнение без значения ученика: корень 50/3 был бы ответом, которого нет в записи.
        self.assertEqual(calc.facts('100 − 2P = 4P'), [])
        facts = ' '.join(calc.facts('x^2 - 5x + 6 = 0, x = 2'))
        self.assertNotIn('3', facts.replace('x^2 - 5x + 6', ''))
        self.assertEqual(calc.facts('MR = MC'), [])
        self.assertEqual(calc.facts('Ответ: 42'), [])
        self.assertEqual(calc.facts('Выручка 20% от 150 = 30'), [])  # слова не считаем

    def test_facts_are_bounded(self):
        many = ', '.join('%d+1 = %d' % (i, i) for i in range(20))
        self.assertEqual(len(calc.facts(many)), calc.MAX_FACTS)


class ModelChoiceTests(SimpleTestCase):
    def test_flash_only_for_simple_modes_and_only_with_flag(self):
        self.assertEqual(service.pick_model('hint', 'glm-5.3'), 'glm-5.3')
        with override_settings(ASSISTANT_FLASH_SIMPLE=True, ASSISTANT_SIMPLE_MODEL='glm-5.3-flash'):
            for mode in ('hint', 'explain', 'theory'):
                self.assertEqual(service.pick_model(mode, 'glm-5.3'), 'glm-5.3-flash')
            for mode in ('solve', 'check', 'dispute', 'olympiad'):
                self.assertEqual(service.pick_model(mode, 'glm-5.3'), 'glm-5.3')

    def test_flash_price_is_known(self):
        from django.conf import settings

        self.assertIn('glm-5.3-flash', settings.AI_PRICES)
        self.assertIn('glm-4.6v-flash', settings.AI_PRICES)
        self.assertIn('glm-4.6v', settings.AI_PRICES)

    def test_calc_facts_only_in_check_dispute_hint(self):
        for mode in ('check', 'dispute', 'hint'):
            self.assertTrue(service.server_checked(mode, '120/4 = 40'))
        for mode in ('explain', 'solve', 'plan', 'olympiad'):
            self.assertEqual(service.server_checked(mode, '120/4 = 40'), [])


class ParseReplyTests(SimpleTestCase):
    def test_variants(self):
        self.assertEqual(fragment.parse_reply('{"action":"confirm","text":"P = 30","confidence":0.8}'),
                         ('P = 30', 0.8))
        self.assertEqual(fragment.parse_reply('```json\n{"action":"confirm","text":"Q","confidence":7}\n```'),
                         ('Q', 1.0))
        self.assertEqual(fragment.parse_reply('{"action":"reread","text":"x"}'), ('', 0.0))
        self.assertEqual(fragment.parse_reply('Q = 40'), ('Q = 40', None))


def wide_jpeg():
    """JPEG 3000×200 с EXIF «PhoneMaker»: метаданные и размер должны уйти до отправки."""
    from PIL import Image

    img = Image.new('RGB', (3000, 200), 'white')
    exif = Image.Exif()
    exif[0x010F] = 'PhoneMaker'
    out = io.BytesIO()
    img.save(out, format='JPEG', exif=exif.tobytes())
    return out.getvalue()


class _Http429(Exception):
    status_code = 429


class _Http500(Exception):
    status_code = 500


LIVE = dict(ASSISTANT_FRAGMENT_LIVE=True, ASSISTANT_VISION_PROVIDER='glm',
            ASSISTANT_VISION_MODEL='glm-4.6v-flash', ASSISTANT_VISION_FALLBACK_MODEL='glm-4.6v')


@override_settings(**LIVE)
class GlmVisionTests(_FragmentBase):
    def setUp(self):
        super().setUp()
        over = override_settings(**LIVE)
        over.enable()
        self.addCleanup(over.disable)
        self.bodies = []
        self.answers = []

    def transport(self, body):
        self.bodies.append(body)
        answer = self.answers.pop(0) if self.answers else (
            '{"action":"confirm","text":"120/4 = 40","confidence":0.93}')
        if isinstance(answer, Exception):
            raise answer
        return {'text': answer, 'input_tokens': 370, 'output_tokens': 40}

    def glm_read(self, image=None):
        with patch.object(fragment.Glm, 'send', lambda _self, body: self.transport(body)):
            return self.read(image or png())

    def test_image_leaves_without_name_exif_and_oversize(self):
        from PIL import Image

        r = self.glm_read(wide_jpeg())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(self.bodies), 1)
        body = self.bodies[0]
        self.assertEqual(body['model'], 'glm-4.6v-flash')
        self.assertEqual(body['thinking'], {'type': 'disabled'})
        self.assertNotIn('f.png', json.dumps(body))
        url = body['messages'][0]['content'][1]['image_url']['url']
        self.assertTrue(url.startswith('data:image/png;base64,'))
        raw = base64.b64decode(url.split(',', 1)[1])
        self.assertNotIn(b'PhoneMaker', raw)
        img = Image.open(io.BytesIO(raw))
        self.assertLessEqual(max(img.size), fragment.MAX_SIDE)
        self.assertFalse(img.getexif())
        prompt = body['messages'][0]['content'][0]['text']
        self.assertIn('Не решай', prompt)
        self.assertIn('не исправляй', prompt)

    def test_reply_has_line_confidence_and_is_metered(self):
        out = self.glm_read().json()
        self.assertEqual(out['text'], '120/4 = 40')
        self.assertEqual(out['confidence'], 0.93)
        self.assertEqual(out['provider'], 'glm')
        self.assertEqual(out['model'], 'glm-4.6v-flash')
        self.assertEqual(out['rub'], 0)  # Flash бесплатна по тарифу Z.ai
        log = AiUsageLog.objects.get(kind='assistant', provider='glm')
        self.assertEqual((log.model_name, log.input_tokens, log.output_tokens),
                         ('glm-4.6v-flash', 370, 40))
        self.assertTrue(AssistantReservation.objects.exists())
        self.assertFalse(AssistantReservation.objects.filter(closed=False).exists())

    def test_unknown_price_refuses_before_sending(self):
        with override_settings(ASSISTANT_VISION_MODEL='glm-vision-unpriced'):
            r = self.glm_read()
        self.assertEqual(r.status_code, 400)
        self.assertIn('цена', r.json()['error'])
        self.assertEqual(self.bodies, [])

    def test_over_budget_refuses_before_sending(self):
        with override_settings(ASSISTANT_VISION_MODEL='glm-4.6v', ASSISTANT_MONTH_CAP_RUB=0):
            r = self.glm_read()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.bodies, [])

    def test_overload_goes_once_to_spare_model(self):
        self.answers = [_Http429('busy')]
        out = self.glm_read().json()
        self.assertEqual([b['model'] for b in self.bodies], ['glm-4.6v-flash', 'glm-4.6v'])
        self.assertEqual(out['model'], 'glm-4.6v')
        self.assertGreater(out['rub'], 0)
        self.assertFalse(AssistantReservation.objects.filter(closed=False).exists())

    def test_overload_twice_or_without_spare_is_refused_no_retries(self):
        self.answers = [_Http429('busy'), _Http429('busy')]
        self.assertEqual(self.glm_read().status_code, 400)
        self.assertEqual(len(self.bodies), 2)
        self.bodies, self.answers = [], [_Http429('busy')]
        with override_settings(ASSISTANT_VISION_FALLBACK_MODEL=''):
            self.assertEqual(self.glm_read().status_code, 400)
        self.assertEqual(len(self.bodies), 1)

    def test_server_error_keeps_reservation_unsettled(self):
        self.answers = [_Http500('down')]
        self.assertEqual(self.glm_read().status_code, 400)
        self.assertEqual(len(self.bodies), 1)  # на 500 запасную не зовём: исход неизвестен
        self.assertTrue(AssistantReservation.objects.filter(closed=False, unsettled=True).exists())

    def test_live_flag_off_sends_nothing(self):
        with override_settings(ASSISTANT_FRAGMENT_LIVE=False):
            self.assertEqual(self.glm_read().status_code, 400)
        self.assertEqual(self.bodies, [])

    def test_quota_module_is_optional_and_respected(self):
        self.assertEqual(self.glm_read().status_code, 200)  # модуля нет: работает
        for verdict in (False, {'ok': False, 'error': 'Лимит фото на сегодня.'}):
            mod = types.ModuleType('catalog.assistant.quota')
            mod.check = lambda user, kind, _v=verdict: _v
            self.bodies = []
            with patch.dict(sys.modules, {'catalog.assistant.quota': mod}):
                r = self.glm_read()
            self.assertEqual(r.status_code, 400)
            self.assertEqual(self.bodies, [])
        mod = types.ModuleType('catalog.assistant.quota')
        calls = []
        mod.check = lambda user, kind: calls.append(kind) or True
        with patch.dict(sys.modules, {'catalog.assistant.quota': mod}):
            self.assertEqual(self.glm_read().status_code, 200)
        self.assertEqual(calls, ['vision'])

    def test_full_flow_read_confirm_check_with_server_facts(self):
        seen = self.glm_read().json()
        out = self.check(token=seen['token'], verdict='ok').json()
        self.assertEqual(out['mode'], 'check')
        payload = self.last_payload()
        self.assertEqual(payload['student_attempt'], '120/4 = 40')
        self.assertEqual(payload['server_checked'],
                         ['сервер проверил: неверно: 120/4 = 30, а не 40'])
        self.assertIn(prompts.CALC_NOTE, self.seen[-1][0])
        turn = ChatTurn.objects.filter(user=self.user).latest('pk')
        self.assertEqual(turn.model, 'glm-5.3')
        self.assert_no_canary()

    def test_check_stays_on_heavy_model_with_flash_flag(self):
        seen = self.glm_read().json()
        with override_settings(ASSISTANT_FLASH_SIMPLE=True):
            self.check(token=seen['token'], verdict='fix', text='Q = 100 − 2P, P = 30 ⇒ Q = 40')
        turn = ChatTurn.objects.filter(user=self.user).latest('pk')
        self.assertEqual((turn.effective_mode, turn.model), ('check', 'glm-5.3'))
        self.assertIn('верно', ' '.join(self.last_payload()['server_checked']))


class SimpleModelTurnTests(_FragmentBase):
    def test_hint_goes_to_flash_only_with_flag(self):
        for flag, expected in ((False, 'glm-5.3'), (True, 'glm-5.3-flash')):
            with override_settings(ASSISTANT_FLASH_SIMPLE=flag):
                self.card('Дай подсказку, с чего начать', mode='hint')
            turn = ChatTurn.objects.filter(user=self.user).latest('pk')
            if turn.effective_mode != 'hint':
                self.skipTest('карточка выбрала режим %s' % turn.effective_mode)
            self.assertEqual(turn.model, expected)
