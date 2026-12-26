"""Ответ помощника на экране: 30 ответов в окне, карточке и на главной, из реплик и из истории.

Порог выпуска 22.12.2026: ни одного сырого `$`, `\\frac`, `**`, `###` и строки таблицы. Раннер —
`assistant_render_runner.mjs`, тексты — `data/assistant_answers.json` (синтетические).
Нет node или Playwright — тест пропускается.
"""
import json
import os
import re
import shutil
import subprocess

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import override_settings, tag
from django.urls import reverse

from problems.tests.factories import make_problem, make_user

from .test_assistant import FLAGS

HERE = os.path.dirname(__file__)
RUNNER = os.path.join(HERE, 'assistant_render_runner.mjs')
DATA = os.path.join(HERE, 'data', 'assistant_answers.json')
#: Сырая разметка, которую ученик не должен видеть. Доллар перед цифрой — валюта.
RAW = re.compile(r'\\[a-zA-Z]+|\\[()\[\]$]|\*\*|^\s*#{1,6}\s|^\s*\|.*\||\|\s*:?-{3,}|\$(?!\d)|^\s*-{3,}\s*$', re.M)
PLACES = ('window', 'window_history', 'home', 'home_history', 'card', 'card_history')


# ⚠️ ПРИЧИНА МЕТКИ `serial`: живой сервер и Chromium отдельным процессом node —
# внешние ресурсы, поделить их между воркерами шага A нельзя.
@tag('catalog', 'browser', 'serial')
class AssistantRenderBrowserTest(StaticLiveServerTestCase):

    def test_thirty_answers_have_no_raw_markup_in_three_places(self):
        node = shutil.which('node')
        if not node or not os.path.isdir(os.path.join(settings.BASE_DIR, 'node_modules', 'playwright')):
            self.skipTest('нет node или playwright')
        cache.clear()
        user = make_user('render_user')
        problem = make_problem('Монополист выбирает выпуск.', answer='40')
        self.client.force_login(user)
        env = dict(os.environ, R_BASE=self.live_server_url, R_DATA=DATA,
                   R_RAW=RAW.pattern, R_SESSION=self.client.cookies['sessionid'].value,
                   R_CARD=reverse('catalog:problem_detail', args=[problem.pk]))
        with override_settings(**FLAGS, ASSISTANT_PILOT_USER_IDS=[user.pk]):
            res = subprocess.run([node, RUNNER], env=env, cwd=str(settings.BASE_DIR), capture_output=True,
                                 text=True, encoding='utf-8', errors='replace', timeout=300)
        out = (res.stdout or '') + (res.stderr or '')
        if res.returncode == 3:
            self.skipTest('браузер не поднялся:\n' + out[-1500:])
        self.assertIn('###RENDER-JSON###', out, out[-2000:])
        data = json.loads(out.split('###RENDER-JSON###', 1)[1].strip().splitlines()[0])
        with open(DATA, encoding='utf-8') as fh:
            answers = json.load(fh)
        self.assertEqual(data['cites'].get('answers'),
                         {'text': 'Ставка 16 %1, прежняя.', 'hrefs': ['https://cbr.ru/']})
        self.assertNotIn('fail', data['stream'])
        for row in data['stream']['answers']:
            with self.subTest(place='stream', answer=row['id']):
                self.assertEqual((row['bad'], row['lost'], row['same']), ([], 0, True))
        for place in PLACES:
            row = data.get(place) or {'fail': 'экран не проверен'}
            with self.subTest(place=place):
                self.assertNotIn('fail', row)
                self.assertEqual(row['errors'], [])
                self.assertEqual(len(row['answers']), len(answers))
            for want, seen in zip(answers, row.get('answers', [])):
                with self.subTest(place=place, answer=want['id']):
                    self.assertEqual(RAW.findall(seen['text']), [], seen['text'][:400])
                    self.assertEqual(seen['math'], want['math'])
                    self.assertEqual((seen['bad'], seen['evil']), (0, 0))
                    self.assertEqual(seen['tables'], want['tables'])
                    for key in ('lists', 'quote'):
                        if key in want:
                            self.assertEqual(seen[key], want[key])
                    for piece in want['has']:
                        self.assertIn(piece, seen['text'])
                    if 'links' in want:
                        self.assertEqual(seen['links'], ['https://iloveeconomics.ru/', '/calc2/'])
