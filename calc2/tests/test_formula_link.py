"""Вход по формулам проверяется вместе с настоящими полями и пересчётом моделей."""
import shutil
import subprocess

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import tag


@tag('calc2', 'browser', 'serial')  # Общий ресурс браузерных проверок — живой сервер и Chromium.
class FormulaLinkTests(StaticLiveServerTestCase):
    def test_formula_link(self):
        node = shutil.which('node')
        self.assertIsNotNone(node, 'Для проверки ссылок нужны Node и Playwright.')
        result = subprocess.run(
            [node, 'calc2/tests/formula_link_probe.mjs', self.live_server_url],
            cwd=settings.BASE_DIR, capture_output=True, text=True, encoding='utf-8', timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
