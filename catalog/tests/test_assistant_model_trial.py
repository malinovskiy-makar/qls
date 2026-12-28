"""Сравнение моделей: разбор ответов, счёт, предел денег. Ни одного сетевого вызова."""
import json
import os
import tempfile
from io import BytesIO, StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from PIL import Image

from catalog.management.commands import assistant_model_trial as trial
from problems.ai import providers

GLM = 'glm:glm-5.4:low'


class TrialTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.calls = []
        page = os.path.join(self.dir, 'page.png')
        Image.new('RGB', (3000, 2000), 'white').save(page)
        self.works = self.write('works.jsonl', [
            {'id': 'w%d' % n, 'statement': 'Условие', 'criteria': 'К1', 'solution': '', 'max': 10, 'jury': jury, 'files': [page],
             'hard_to_read': n == 2} for n, jury in ((1, 6), (2, 3))])
        self.tasks = self.write('tasks.jsonl', [{'id': 't1', 'statement': 'Найдите P', 'answer': 'P = 5'}])

    def write(self, name, rows):
        path = os.path.join(self.dir, name)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows))
        return path

    def run_it(self, *args, reply=None, models=GLM, env='1'):
        def complete(_, system, text, schema, model, limit, timeout=None, images=None):
            self.calls.append((system[0], text, images))
            got = reply(system[0], text)
            if isinstance(got, Exception):
                raise got
            return providers.Reply(got, input_tokens=1000, output_tokens=1000)

        out = StringIO()
        with mock.patch.object(providers.GLMProvider, 'complete', complete), \
                mock.patch.dict('os.environ', GLM_API_KEY='test', ASSISTANT_LIVE_APPROVED=env):
            call_command('assistant_model_trial', *args, '--out', os.path.join(self.dir, 'out'), '--models', models,
                         '--threads', '1', stdout=out)
        return out.getvalue()

    def works_run(self, *more, **kw):
        return self.run_it('works', '--set', self.works, '--approval', 'тест', *more, **kw)

    def test_scores_against_jury(self):
        text = self.works_run(reply=lambda s, t: 'Итак {"x": 1}. {"parts": [], "total": "6"}')
        self.assertIn('средняя ошибка 15.0% балла | в пределах 10%: 50% | сдвиг +15.0% | трудный почерк 30.0%', text)
        kind, page = self.calls[0][2][0]
        self.assertEqual(kind, 'image/jpeg')
        self.assertEqual(max(Image.open(BytesIO(page)).size), 1600)

    def test_done_is_not_paid_twice_and_failed_is_repeated(self):
        answers = iter([providers.ProviderError('сеть'), '{"total": 3}', '{"total": 6}'])
        self.works_run(reply=lambda s, t: next(answers))
        self.assertEqual(len(self.calls), 2)
        text = self.works_run(reply=lambda s, t: next(answers))
        self.assertEqual(len(self.calls), 3)
        self.assertIn('2 сл., сбоев 0', text)

    def test_reader_transcribes_once_and_is_named(self):
        text = self.works_run('--reader', 'glm:glm-5.3-flash:low',
                              reply=lambda s, t: '1| P = 5' if s == trial.review.READ else '{"total": 6}')
        self.assertIn(GLM + ' + читает glm:glm-5.3-flash:low', text)
        self.assertIn('1| P = 5', self.calls[1][1])

    def test_cap_stops_before_the_call(self):
        text = self.works_run('--cap-usd', '0.01', reply=lambda s, t: '{"total": 6}')
        self.assertIn('Остановлено', text)
        self.assertEqual(self.calls, [])

    def test_tasks_are_judged(self):
        text = self.run_it('tasks', '--set', self.tasks, '--approval', 'тест',
                           reply=lambda s, t: '{"correct": true, "why": ""}' if s == trial.JUDGE else 'Шаги\nОТВЕТ: P = 5')
        self.assertIn('верно 100%', text)
        self.assertNotIn('Шаги', self.calls[1][1])

    def test_nothing_is_paid_without_approval_and_price(self):
        self.assertIn('примерно $', self.run_it('works', '--set', self.works, '--plan', env=''))
        with self.assertRaises(CommandError):
            self.run_it('works', '--set', self.works)
        with self.assertRaises(CommandError):
            self.works_run(models='glm:unknown:low')
        self.assertEqual(self.calls, [])
