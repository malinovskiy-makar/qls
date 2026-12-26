"""Сторож временного исключения pip-audit (CVE-2026-137940, Pillow 13.0.0).

Дыра сидит в целочисленном делении `ImageMath`. Исключение в `ci.yml` законно,
только пока сайт этот модуль не использует. Выйдет Pillow с исправлением —
обновить лок, убрать `--ignore-vuln` и этот файл.
"""
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)
APPS = ('problems', 'catalog', 'teacher', 'student', 'game', 'calc2', 'calendar_stub', 'config',
        'olympiads', 'vp', 'legal')


class PillowExceptionTests(SimpleTestCase):
    def test_imagemath_is_not_used(self):
        found = [str(p.relative_to(ROOT)) for app in APPS for p in (ROOT / app).rglob('*.py')
                 if p != Path(__file__).resolve() and 'ImageMath' in p.read_text(encoding='utf-8')]
        self.assertEqual(found, [], 'ImageMath при Pillow 13.0.0 уязвим: уберите его или исключение из ci.yml')
