"""Чат на главной: сброс беседы и «Разобрать здесь» (ревью 20.12.2026, TAB03–05).

Блок окна помощника из static/home/home.js исполняется в node на подмене DOM и fetch
(catalog/tests/js/home_chat_harness.js): без браузера и сети. Нет node — тест пропускается.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

HARNESS = Path(__file__).parent / 'js' / 'home_chat_harness.js'
HOME_JS = Path(settings.BASE_DIR) / 'static' / 'home' / 'home.js'


class HomeChatGenerationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        node = shutil.which('node')
        if not node:
            raise unittest.SkipTest('нет node')
        run = subprocess.run([node, str(HARNESS), str(HOME_JS)], capture_output=True,
                             text=True, encoding='utf-8', timeout=60)
        if run.returncode:
            raise AssertionError(run.stderr[-2000:])
        cls.out = json.loads(run.stdout)

    def test_late_reply_after_new_talk_is_dropped(self):
        self.assertEqual(self.out['late_reply_msgs'], [])
        self.assertEqual(self.out['next_thread'], '')

    def test_in_progress_retry_dies_with_the_old_talk(self):
        self.assertEqual(self.out['retry_after_reset'], 1)
        self.assertEqual(self.out['retry_msgs'], [])

    def test_question_waits_for_task_and_goes_once_with_last_choice(self):
        self.assertEqual(self.out['sent_before_bind'], 0)
        self.assertEqual(self.out['field_kept'], 'С чего начать?')
        self.assertEqual(self.out['after_bind'], [['С чего начать?', 'TOKEN-B']])
        self.assertEqual(self.out['field_after'], '')

    def test_bind_error_keeps_text_and_says_how_to_retry(self):
        self.assertEqual(self.out['err_turns'], 0)
        self.assertEqual(self.out['err_field'], 'Мой ход: P = 40')
        self.assertIn('ещё раз', self.out['err_last'][1])

    def test_other_account_talk_is_not_restored(self):
        self.assertEqual(self.out['foreign_restored'], 0)
        self.assertFalse(self.out['foreign_kept'])
