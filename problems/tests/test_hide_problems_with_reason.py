"""Скрытие задач по списку с причиной (разбор аудита 19.12.2026)."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from problems.models import Problem, ReviewVerdict
from problems.tests.factories import make_problem

MODULE = 'problems.management.commands.hide_problems_with_reason'


class HideWithReasonTests(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        patcher = patch(MODULE + '.OUT_DIR', str(self.dir))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.good = make_problem('Условие с дефектом.', title='Автоматы')
        self.other = make_problem('Чужая задача под тем же номером.', title='Совсем другое')
        self.file = self.dir / 'list.json'
        self.file.write_text(json.dumps({'bundle': 'hide_test', 'problems': [
            {'id': self.good.pk, 'title_starts': 'Автоматы', 'reason': 'нет ответа'},
            {'id': self.other.pk, 'title_starts': 'Автоматы', 'reason': 'нет ответа'},
        ]}, ensure_ascii=False), encoding='utf-8')

    def run_cmd(self, *args):
        call_command('hide_problems_with_reason', str(self.file), *args, stdout=open('/dev/null', 'w'))

    def test_dry_run_changes_nothing(self):
        self.run_cmd()
        self.good.refresh_from_db()
        self.assertEqual(self.good.status, Problem.Status.PUBLISHED)
        self.assertFalse(ReviewVerdict.objects.exists())

    def test_apply_hides_with_reason_and_skips_foreign_number(self):
        self.run_cmd('--apply')
        self.good.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.good.status, Problem.Status.HIDDEN)
        self.assertEqual(self.other.status, Problem.Status.PUBLISHED)
        verdict = ReviewVerdict.objects.get(problem=self.good)
        self.assertEqual((verdict.bundle, verdict.comment), ('hide_test', 'нет ответа'))
        self.assertFalse(ReviewVerdict.objects.filter(problem=self.other).exists())

    def test_revert_restores_status_and_drops_reason(self):
        self.run_cmd('--apply')
        self.run_cmd('--revert', '--apply')
        self.good.refresh_from_db()
        self.assertEqual(self.good.status, Problem.Status.PUBLISHED)
        self.assertFalse(ReviewVerdict.objects.exists())
