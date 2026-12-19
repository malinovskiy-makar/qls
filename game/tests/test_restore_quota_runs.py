# -*- coding: utf-8 -*-
u"""Возврат в таблицу раундов, отсечённых дневным лимитом (19.12.2026)."""
import glob
import io
import os
import tempfile
from unittest import mock

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase

from game import config, leaderboard as lb
from game.models import GameResult, make_result_code
from problems.models import User


def res(user, score, ranked, reason=''):
    return GameResult.objects.create(
        code=make_result_code(), mode='blitz', user=user, score=score,
        correct_count=9, ranked=ranked, unranked_reason=reason,
        is_unfiltered=True, economy_version=config.ECONOMY_VERSION)


class RestoreQuotaRunsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = User.objects.create_user(username='anya', password='p12345')
        self.b = User.objects.create_user(username='boris', password='p12345')
        res(self.a, 300, True)
        self.cut = res(self.b, 900, False, 'quota_exceeded')   # отсечён лимитом
        self.other = res(self.b, 5000, False, 'difficulty_filter')
        self.dir = tempfile.mkdtemp()

    def run_cmd(self, *args):
        out = io.StringIO()
        call_command('rush_restore_quota_runs', *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        out = self.run_cmd()
        self.assertIn('Раундов с причиной «quota_exceeded»: 1', out)
        self.cut.refresh_from_db()
        self.assertFalse(self.cut.ranked)

    def test_apply_returns_only_quota_runs_and_board_sees_them(self):
        lb.top('blitz', 'all', 'score')            # доска в кэше
        self.run_cmd('--apply', '--snapshot-dir', self.dir)
        self.cut.refresh_from_db()
        self.other.refresh_from_db()
        self.assertTrue(self.cut.ranked)
        self.assertFalse(self.other.ranked)         # другие причины не трогаем
        self.assertEqual([r['username'] for r in lb.top('blitz', 'all', 'score')],
                         ['boris', 'anya'])
        self.assertIn('Раундов с причиной «quota_exceeded»: 0', self.run_cmd())

    def test_revert_puts_everything_back(self):
        self.run_cmd('--apply', '--snapshot-dir', self.dir)
        snap = glob.glob(os.path.join(self.dir, 'rush_restore_quota_*.json'))[0]
        self.run_cmd('--revert', snap)
        self.cut.refresh_from_db()
        self.assertFalse(self.cut.ranked)
        self.assertEqual(self.cut.unranked_reason, 'quota_exceeded')
        self.assertEqual([r['username'] for r in lb.top('blitz', 'all', 'score')], ['anya'])

    def test_refuses_while_limit_is_on(self):
        with mock.patch.object(config, 'RANKED_DAILY_LIMIT', True):
            with self.assertRaises(CommandError):
                self.run_cmd('--apply', '--snapshot-dir', self.dir)
