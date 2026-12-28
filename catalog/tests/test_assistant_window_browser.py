"""Окно помощника в браузере: гонки, правка реплики, страницы решения, съёмка с телефона (22.12.2026).

Раннер — `assistant_window_runner.mjs`. Нет node или Playwright — тест пропускается.
"""
import io
import json
import os
import shutil
import subprocess
import tempfile

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import override_settings, tag
from django.urls import reverse
from PIL import Image

from problems.models_platform import AssistantNote, AssistantThread, ChatAttachment, ChatTurn
from problems.tests.factories import make_problem, make_user

from .test_assistant_agent import AGENT, call

RUNNER = os.path.join(os.path.dirname(__file__), 'assistant_window_runner.mjs')


# ⚠️ ПРИЧИНА МЕТКИ `serial`: живой сервер и Chromium отдельным процессом node —
# внешние ресурсы, поделить их между воркерами шага A нельзя.
@tag('catalog', 'browser', 'serial')
class AssistantWindowBrowserTest(StaticLiveServerTestCase):

    def script(self, messages, specs):
        said = [m['content'] for m in messages if m['role'] == 'user'][-1]
        pictures = isinstance(said, list)
        said = said[0]['text'] if pictures else said
        if 'student_confirmed_reading' in said:
            return ['Первая ошибка на странице 1, строка 2. Дальше не проверял.']
        if pictures and 'проверь' in said.lower():
            return [call('confirm_reading', page=1, top=20, bottom=60, text='$Q = 3000 - 140P$\n$P \\le 30$')]
        return ['Ответ на реплику: %s.' % said.rsplit('\n', 1)[-1]]

    def test_window(self):
        node = shutil.which('node')
        if not node or not os.path.isdir(os.path.join(settings.BASE_DIR, 'node_modules', 'playwright')):
            self.skipTest('нет node или playwright')
        cache.clear()
        user = make_user('window_user')
        problem = make_problem('Монополист выбирает выпуск при $P = 100 - 2Q$.', answer='40', difficulty=2, title='Выпуск монополиста')
        for text in ('10 класс, готовится к региону ВсОШ', 'Трудно даются задачи на монополию с налогом', 'Удобнее объяснять на числах'):
            AssistantNote.objects.create(user=user, text=text)
        self.client.force_login(user)
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as work:
            for n, colour in ((1, 'white'), (2, 'black')):
                buf = io.BytesIO()
                Image.new('RGB', (600, 800), colour).save(buf, 'JPEG')
                with open(os.path.join(work, 'лист%d.jpg' % n), 'wb') as f:
                    f.write(buf.getvalue())
            env = dict(os.environ, W_BASE=self.live_server_url, W_SESSION=self.client.cookies['sessionid'].value,
                       W_PROBLEM=str(problem.pk), W_FILES=work)
            with override_settings(**AGENT, ASSISTANT_MEMORY=True, ASSISTANT_PILOT_USER_IDS=[user.pk], AI_FAKE_SCRIPT=self.script,
                                   MEDIA_ROOT=media, ASSISTANT_VISION_DAY_LIMIT=20):
                res = subprocess.run([node, RUNNER], env=env, cwd=str(settings.BASE_DIR), capture_output=True,
                                     text=True, encoding='utf-8', errors='replace', timeout=240)
        out = (res.stdout or '') + (res.stderr or '')
        if res.returncode == 3:
            self.skipTest('браузер не поднялся:\n' + out[-1500:])
        self.assertIn('###WINDOW-JSON###', out, out[-2000:])
        got = json.loads(out.split('###WINDOW-JSON###', 1)[1].strip().splitlines()[0])
        for name, row in got.items():
            with self.subTest(check=name):
                self.assertEqual(row.get('fail', ''), '')
                self.assertEqual(row['errors'], [])
        # Правка реплики: прежний ход остался в базе помеченным, в разговоре он один.
        turns = ChatTurn.objects.filter(user=user, user_text__in=('первый вариант', 'второй вариант'))
        self.assertEqual({t.user_text: t.replaced for t in turns}, {'первый вариант': True, 'второй вариант': False})
        # Исправленное чтение ушло серверу словами ученика, страницы стоят в выбранном порядке.
        work_turn = ChatTurn.objects.get(user=user, user_text='проверь решение')
        self.assertEqual([f['name'] for f in work_turn.envelope['files']], ['лист2.jpg', 'лист1.jpg'])
        # Телефон без входа добавил страницу в открытый разговор.
        self.assertTrue(ChatAttachment.objects.filter(user=user, name__startswith='лист1').count() >= 2)
        self.assertEqual(AssistantThread.objects.filter(user=user, title='Моё название', pinned=True).count(), 1)
        self.assertEqual(AssistantThread.objects.filter(user=user, deleted_at__isnull=False).count(), 1)
