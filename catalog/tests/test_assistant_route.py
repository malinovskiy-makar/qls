"""Какая модель ведёт ход: по умолчанию одна, простые ходы уходят другой только по флагу. Сети нет."""
from django.test import SimpleTestCase, override_settings

from catalog.assistant import route
from problems.models_platform import ChatTurn

from .test_assistant_agent import _Agent

MAIN = override_settings(ASSISTANT_PROVIDER='glm', ASSISTANT_AGENT_MODEL='glm-5.4')
ROUTES = override_settings(ASSISTANT_ROUTES={'lore': 'deepseek:deepseek-flash'})


@MAIN
class ChooseTests(SimpleTestCase):
    LORE = 'Когда региональный этап ВсОШ по экономике?'

    def test_one_model_by_default(self):
        self.assertEqual(route.choose(self.LORE), ('glm', 'glm-5.4'))

    @ROUTES
    def test_simple_turn_goes_to_the_routed_model(self):
        self.assertEqual(route.choose(self.LORE), ('deepseek', 'deepseek-flash'))

    @ROUTES
    def test_task_pages_and_maths_stay_on_the_main_model(self):
        self.assertEqual(route.choose(self.LORE, problem=object()), ('glm', 'glm-5.4'))
        self.assertEqual(route.choose(self.LORE, pages=[object()]), ('glm', 'glm-5.4'))
        self.assertEqual(route.choose('На ВсОШ дали P = 100 - Q, как искать MR?'), ('glm', 'glm-5.4'))
        self.assertEqual(route.choose('Как решать задачи на монополию?'), ('glm', 'glm-5.4'))

    @override_settings(ASSISTANT_CHECK_MODEL='anthropic:claude-sonnet-5-6')
    def test_pages_go_to_the_model_that_checks_work(self):
        self.assertEqual(route.choose('проверь', 'check', None, [1]), ('anthropic', 'claude-sonnet-5-6'))
        self.assertEqual(route.choose('проверь', 'check', None, [])[0], 'glm')
        with override_settings(ASSISTANT_CHECK_MODEL='anthropic:no-such-model'):
            self.assertEqual(route.choose('проверь', 'check', None, [1])[0], 'glm')

    @override_settings(ASSISTANT_ROUTES={'lore': 'deepseek:no-such-model'})
    def test_model_without_a_price_is_not_used(self):
        self.assertEqual(route.choose(self.LORE), ('glm', 'glm-5.4'))


class RoutedTurnTests(_Agent):
    @override_settings(ASSISTANT_ROUTES={'lore': 'fake:deepseek-flash'})
    def test_turn_is_logged_with_the_model_that_led_it(self):
        self.ask(ChooseTests.LORE)
        self.assertEqual(ChatTurn.objects.latest('pk').model, 'deepseek-flash')
        self.ask('Как решать задачи на монополию, если P = 100 - Q?')
        self.assertNotEqual(ChatTurn.objects.latest('pk').model, 'deepseek-flash')
