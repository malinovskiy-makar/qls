"""Синий ящик доски: вопрос помощнику про обведённый кусок (catalog/board_ask.py).

Сторожит границы: только вошедший, картинка — только PNG/JPEG, в модель уходят
картинка куска и условие видимой задачи, без полей профиля.
"""
import base64
import io
import json

from django.core.cache import cache
from django.test import TestCase, override_settings
from PIL import Image

from problems.tests.factories import make_problem, make_user

URL = '/catalog/api/board-ask/'


def _png():
    buf = io.BytesIO()
    Image.new('RGB', (30, 20), (255, 255, 255)).save(buf, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def _capture(store):
    def fake(system_blocks, user_text):
        store['text'] = user_text
        store['system'] = ' '.join(system_blocks)
        return json.dumps({'reply': 'Во второй строке MR записан неверно.'}, ensure_ascii=False)
    return fake


@override_settings(AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_MODEL='m',
                   CATALOG_CHAT_VISION_MODEL='')
class BoardAskTests(TestCase):
    def setUp(self):
        cache.clear()
        self.problem = make_problem('Монополист: спрос Q = 100 − P.', answer='Q = 40')
        self.hidden = make_problem('Скрытая шлюзом задача.', flagged=True)
        self.user = make_user('аня', first_name='Анна', email='anna@example.org')

    def post(self, **body):
        body.setdefault('mode', 'mistake')
        body.setdefault('image', _png())
        return self.client.post(URL, json.dumps(body), content_type='application/json')

    def test_guest_is_refused(self):
        self.assertEqual(self.post().status_code, 403)

    def test_reply_and_what_goes_to_the_model(self):
        from problems.tests.profile_markers import FORBIDDEN, fill_profile_with_markers
        fill_profile_with_markers(self.user)
        self.client.force_login(self.user)
        seen = {}
        with override_settings(AI_FAKE_REPLY=_capture(seen)):
            data = self.post(problem_id=self.problem.pk).json()
        self.assertEqual(data['reply'], 'Во второй строке MR записан неверно.')
        self.assertIn('Монополист: спрос Q = 100 − P.', seen['text'])
        self.assertIn('Найди первую ошибку', seen['text'])
        self.assertIn('sha256', seen['text'])
        self.assertNotIn('Q = 40', seen['text'])  # ответ задачи помощнику не даётся
        for absent in ('Анна', 'anna@example.org', 'аня') + FORBIDDEN:
            self.assertNotIn(absent, seen['text'])
            self.assertNotIn(absent, seen['system'])

    def test_own_question_without_the_main_assistant(self):
        # Основной помощник человеку закрыт: доска всё равно шлёт turn_uuid и ask.
        self.client.force_login(self.user)
        seen = {}
        with override_settings(AI_FAKE_REPLY=_capture(seen)):
            r = self.post(mode='ask', question='Почему MR круче спроса?' + 'я' * 2000,
                          turn_uuid='989c96a2-18a2-4493-84e7-0e3502b45187', stream=True)
        self.assertEqual(r.json()['reply'], 'Во второй строке MR записан неверно.')
        self.assertIn('Почему MR круче спроса?', seen['text'])
        self.assertLess(seen['text'].count('я'), 1100)
        self.assertEqual(self.post(mode='ask').status_code, 400)

    def test_hidden_problem_text_is_not_sent(self):
        self.client.force_login(self.user)
        seen = {}
        with override_settings(AI_FAKE_REPLY=_capture(seen)):
            self.post(problem_id=self.hidden.pk)
        self.assertNotIn('Скрытая шлюзом задача.', seen['text'])

    def test_bad_image_and_mode(self):
        self.client.force_login(self.user)
        self.assertEqual(self.post(image='data:image/svg+xml;base64,PHN2Zz4=').status_code, 400)
        self.assertEqual(self.post(image='data:image/png;base64,' + base64.b64encode(b'<svg>').decode()).status_code, 400)
        self.assertEqual(self.post(image='data:image/png;base64,@@@').status_code, 400)
        self.assertEqual(self.post(mode='solve_for_me').status_code, 400)
