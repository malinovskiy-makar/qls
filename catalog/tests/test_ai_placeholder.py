"""Заглушка ИИ (AI_PLACEHOLDER, сведение для dev 19.12.2026).

С флагом модель не вызывается вовсе, даже при настроенном поставщике: чат и
проверка недоступны, а на месте ступени «Спросить ИИ» — неактивная плашка
«ИИ-помощник выключен» (слова-обещания в каталоге запрещены, test_no_slop). Без флага всё как раньше.
"""
import json

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog import chat
from problems.ai import core as ai
from problems.tests.factories import make_problem, make_topic, make_user

SOON = 'ИИ-помощник выключен'


@override_settings(AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_MODEL='m')
class AiPlaceholderTests(TestCase):
    def setUp(self):
        cache.clear()
        self.problem = make_problem('Две фирмы выбирают выпуск.', title='Курно',
                                    topic=make_topic('Олигополия'), answer='q = 10',
                                    solution='Эталон.')
        self.user = make_user('ученик')
        self.page = reverse('catalog:problem_detail', args=[self.problem.pk])

    def test_without_flag_chat_is_there(self):
        self.client.force_login(self.user)
        html = self.client.get(self.page).content.decode()
        self.assertTrue(chat.is_available())
        self.assertIn('data-step="ai"', html)
        self.assertNotIn(SOON, html)

    @override_settings(AI_PLACEHOLDER=True)
    def test_flag_turns_model_off_and_shows_soon(self):
        self.assertFalse(chat.is_available())
        self.assertFalse(ai.is_available())
        self.assertIn('выключен', ai.unavailable_reason())
        self.client.force_login(self.user)
        html = self.client.get(self.page).content.decode()
        self.assertIn(SOON, html)
        self.assertNotIn('data-step="ai"', html)
        self.assertNotIn('data-ask-part', html)

    @override_settings(AI_PLACEHOLDER=True)
    def test_flag_chat_api_refuses_without_calling_model(self):
        self.client.force_login(self.user)
        body = {'problem_id': self.problem.pk, 'message': 'С чего начать?', 'history': []}
        with override_settings(AI_FAKE_REPLY='{"reply": "НЕ ДОЛЖНО ПРИЙТИ"}'):
            response = self.client.post(reverse('catalog:api_chat'), json.dumps(body),
                                        content_type='application/json')
        self.assertNotIn('НЕ ДОЛЖНО ПРИЙТИ', response.content.decode())
