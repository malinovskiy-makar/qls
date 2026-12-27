"""Поток ответа на экране: статус, текст кусками, карточки, «Остановить», варианты, обрыв (22.12.2026).

Раннер — `assistant_stream_runner.mjs`. Нет node или Playwright — тест пропускается.
"""
import json
import os
import shutil
import subprocess
import time
from unittest import mock

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import override_settings, tag
from django.urls import reverse

from catalog.assistant import agent, finder
from problems.models_platform import ChatTurn
from problems.tests.factories import make_problem, make_user

from .test_assistant_agent import AGENT, call

RUNNER = os.path.join(os.path.dirname(__file__), 'assistant_stream_runner.mjs')


def pause(seconds):
    return lambda: time.sleep(seconds)


def slow_select(*args, _real=finder.select, **kw):
    """Поиск на почти пустом банке занимает миллисекунды: «Ищу задачи» и следующий статус приходили одной
    порцией, и на медленной машине наблюдатель видел только последний."""
    time.sleep(0.7)
    return _real(*args, **kw)


# ⚠️ ПРИЧИНА МЕТКИ `serial`: живой сервер и Chromium отдельным процессом node —
# внешние ресурсы, поделить их между воркерами шага A нельзя.
@tag('catalog', 'browser', 'serial')
class AssistantStreamBrowserTest(StaticLiveServerTestCase):

    def script(self, messages, specs):
        asked = messages[-1]['content'] if messages[-1]['role'] == 'user' else ''
        tools = sum(m['role'] == 'tool' for m in messages)
        said = [m['content'] for m in messages if m['role'] == 'user'][-1]
        if 'подбери задачу' in said:
            if not tools:
                return [call('search_tasks', words=['монополист'])]
            if tools == 1:
                return [pause(0.5), call('show_tasks', items=[{'id': self.problem.pk, 'why': 'Разминка на MR = MC'}])]
            return ['Начало ответа. ', 'Ещё. ', pause(1.2), 'Конец ответа.']
        if 'длинный ответ' in said:
            return ['Первая фраза. ', 'Вторая фраза. ', pause(8), 'Хвост, которого быть не должно. ', 'Конец.']
        if 'уточни' in said:
            return [call('ask_choice', question='К чему готовишься?', options=['ВсОШ', 'МОШ'])]
        if asked.endswith('ВсОШ'):
            return ['Ответ про ВсОШ.']
        return ['Ответ после обрыва.']

    def test_three_places(self):
        node = shutil.which('node')
        if not node or not os.path.isdir(os.path.join(settings.BASE_DIR, 'node_modules', 'playwright')):
            self.skipTest('нет node или playwright')
        cache.clear()
        user = make_user('stream_user')
        self.problem = make_problem('Монополист выбирает выпуск.', answer='40', difficulty=2)
        self.client.force_login(user)
        env = dict(os.environ, S_BASE=self.live_server_url, S_SESSION=self.client.cookies['sessionid'].value,
                   S_CARD=reverse('catalog:problem_detail', args=[self.problem.pk]))
        # Здесь проверяем экран: как он рисует текст кусками. Сколько текста сервер держит до проверки, решает
        # `Turn._hold_for`, это проверяет `test_assistant_speed.HoldTests`, а на карточке он держит ответ целиком.
        with override_settings(**AGENT, ASSISTANT_PILOT_USER_IDS=[user.pk], AI_FAKE_SCRIPT=self.script), \
                mock.patch.object(finder, 'select', slow_select), \
                mock.patch.object(agent.Turn, '_hold_for', lambda turn: 0):
            res = subprocess.run([node, RUNNER], env=env, cwd=str(settings.BASE_DIR), capture_output=True,
                                 text=True, encoding='utf-8', errors='replace', timeout=240)
        out = (res.stdout or '') + (res.stderr or '')
        if res.returncode == 3:
            self.skipTest('браузер не поднялся:\n' + out[-1500:])
        self.assertIn('###STREAM-JSON###', out, out[-2000:])
        data = json.loads(out.split('###STREAM-JSON###', 1)[1].strip().splitlines()[0])
        for place, row in data.items():
            with self.subTest(place=place):
                self.assertNotIn('fail', row, row)
                self.assertEqual(row['errors'], [])
                self.assertTrue(any('Ищу задачи' in x for x in row['seen']))
                self.assertTrue(any('Начало ответа.' in x and 'Конец ответа.' not in x for x in row['seen']))
                self.assertEqual(len(row['cards']), 1)
                self.assertIn('Разминка на MR = MC', row['cards'][0]['text'])
                self.assertTrue(row['cards'][0]['href'].startswith(reverse('catalog:problem_detail', args=[self.problem.pk])))
                self.assertIn('Первая фраза. Вторая фраза.', row['stopped'])
                self.assertIn('Ответ остановлен.', row['stopped'])
                self.assertNotIn('Хвост', row['stopped'])
                self.assertIn('Успело прийти.', row['cut'])
                # «Повторить» шлёт тот же ключ, что и оборванная реплика.
                self.assertEqual(row['keys'][-1], row['keys'][-2])
        self.assertEqual(ChatTurn.objects.count(), 15)
