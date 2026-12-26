"""Окно помощника /assistant/ (макет А, 20.12.2026): доступ, ссылка с главной, конфиг страницы."""
import json
import re

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings


@override_settings(WECO_ASSISTANT='staff')
class AssistantWindowTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user('aw_staff', password='x', is_staff=True)
        self.student = User.objects.create_user('aw_student', password='x')

    def test_guest_goes_to_login(self):
        r = self.client.get('/assistant/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('next=/assistant/', r['Location'])

    def test_not_enabled_is_404(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get('/assistant/').status_code, 404)

    @override_settings(WECO_ASSISTANT='off')
    def test_flag_off_is_404_even_for_staff(self):
        self.assertEqual(self.client.get('/assistant/').status_code, 404)  # гость
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/assistant/').status_code, 404)

    def test_staff_gets_window_with_config(self):
        self.client.force_login(self.staff)
        r = self.client.get('/assistant/?thread=not-a-uuid&problem=999999')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('id="aw"', html)
        self.assertIn('assistant/window.js', html)
        self.assertIn('ИИ может ошибаться. Проверяй важное.', html)
        cfg = json.loads(re.search(r'<script id="aw-cfg" type="application/json">(.*?)</script>',
                                   html, re.S).group(1))
        self.assertEqual(cfg['thread'], '')        # мусор вместо uuid не проходит
        self.assertIsNone(cfg['problem'])          # невидимая задача не привязывается
        self.assertEqual(cfg['api']['turn'], '/catalog/api/assistant/turn/')
        self.assertIn('day_left', cfg['quota'])
        self.assertNotIn('\u2014', html.split('<main', 1)[1].split('</main>', 1)[0])

    def test_home_links_window_only_for_enabled(self):
        self.client.force_login(self.staff)
        self.assertIn('href="/assistant/"', self.client.get('/').content.decode())
        self.client.force_login(self.student)
        self.assertNotIn('href="/assistant/"', self.client.get('/').content.decode())
