"""Карточка задачи и главная в браузере: шаг решения, страницы работы, гонки (22.12.2026).

Раннер — `assistant_card_runner.mjs`. Нет node или Playwright — тест пропускается.
"""
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import override_settings, tag
from django.urls import reverse
from PIL import Image

from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem, make_user

from .test_assistant_agent import AGENT, call

RUNNER = os.path.join(os.path.dirname(__file__), 'assistant_card_runner.mjs')
SOLUTION = ('Предельная выручка монополиста равна $MR = 100 - 4Q$.\n\n'
            'Приравниваем её к предельным издержкам и находим выпуск $Q = 20$.')


# ⚠️ ПРИЧИНА МЕТКИ `serial`: живой сервер и Chromium отдельным процессом node —
# внешние ресурсы, поделить их между воркерами шага A нельзя.
@tag('catalog', 'browser', 'serial')
class AssistantCardBrowserTest(StaticLiveServerTestCase):

    def script(self, messages, specs):
        said = [m['content'] for m in messages if m['role'] == 'user'][-1]
        pictures = isinstance(said, list)
        said = said[0]['text'] if pictures else said
        if 'student_confirmed_reading' in said:
            return ['Первая ошибка на странице 1.']
        if pictures and 'проверь' in said.lower():
            return [call('confirm_reading', page=1, top=20, bottom=60, text='$Q = 3000 - 140P$')]
        if 'долгий' in said:
            return ['Начало долгого. ', lambda: time.sleep(1.5), 'Хвост долгого.']
        return ['Ответ на реплику: %s.' % said.rsplit('\n', 1)[-1]]

    def test_card_and_home(self):
        node = shutil.which('node')
        if not node or not os.path.isdir(os.path.join(settings.BASE_DIR, 'node_modules', 'playwright')):
            self.skipTest('нет node или playwright')
        cache.clear()
        user = make_user('card_user')
        problem = make_problem('Монополист: $P = 100 - 2Q$, $MC = 20$.', answer='20', solution=SOLUTION, title='Монополист')
        talked = make_problem('Другая задача про спрос.', answer='7', title='Спрос')
        old = uuid.uuid4()
        ChatTurn.objects.create(user=user, problem=talked, thread=old, client_uuid=uuid.uuid4(), surface='card',
                                user_text='давний вопрос', reply='давний ответ', envelope={'engine': 'agent'})
        self.client.force_login(user)
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as work:
            for n in (1, 2):
                buf = io.BytesIO()
                Image.new('RGB', (600, 800), 'white').save(buf, 'JPEG')
                with open(os.path.join(work, 'лист%d.jpg' % n), 'wb') as f:
                    f.write(buf.getvalue())
            env = dict(os.environ, W_BASE=self.live_server_url, W_SESSION=self.client.cookies['sessionid'].value,
                       W_CARD=reverse('catalog:problem_detail', args=[problem.pk]), W_FILES=work, W_OLD=str(old),
                       W_TALKED=reverse('catalog:problem_detail', args=[talked.pk]))
            with override_settings(**AGENT, ASSISTANT_PILOT_USER_IDS=[user.pk], AI_FAKE_SCRIPT=self.script,
                                   MEDIA_ROOT=media, ASSISTANT_VISION_DAY_LIMIT=20):
                res = subprocess.run([node, RUNNER], env=env, cwd=str(settings.BASE_DIR), capture_output=True,
                                     text=True, encoding='utf-8', errors='replace', timeout=240)
        out = (res.stdout or '') + (res.stderr or '')
        if res.returncode == 3:
            self.skipTest('браузер не поднялся:\n' + out[-1500:])
        self.assertIn('###CARD-JSON###', out, out[-2000:])
        for name, row in json.loads(out.split('###CARD-JSON###', 1)[1].strip().splitlines()[0]).items():
            with self.subTest(check=name):
                self.assertEqual(row.get('fail', ''), '')
                self.assertEqual(row['errors'], [])
