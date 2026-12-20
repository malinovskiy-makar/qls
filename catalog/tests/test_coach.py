"""Предварительные интеграционные тесты на вымышленных данных."""
import json
import uuid
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from catalog import coach
from problems.models_platform import ChatTurn
from problems.tests.factories import make_assignment, make_problem, make_user


class _Setup:
    """Вымышленный ученик, задача №106-подобная, подставной поставщик."""

    def setUp(self):
        self.user = make_user('demo_a')
        self.problem = make_problem('Монополист. Две группы покупателей. Спрос?',
                                    answer='117', solution='NEVER_FORWARD_REFERENCE')
        self.client.force_login(self.user)
        self.seen = []
        self.reply = 'От какой цены начинаешь?'

    def fake(self, blocks, text):
        self.seen.append((blocks, text))
        return json.dumps({'reply': self.reply}, ensure_ascii=False)

    def send(self, message='Как решать?', **kw):
        data = dict(message=message, problem_id=self.problem.pk, **kw)
        with override_settings(AI_FAKE_REPLY=self.fake):
            r = self.client.post(reverse('catalog:api_chat'), json.dumps(data),
                                 content_type='application/json')
        self.assertEqual(r.status_code, 200)
        return r.json()['reply']


@override_settings(WECO_COACH_V2='on', AI_PROVIDER='fake',
                   CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_MODEL='glm-5.3')
class CoachTests(_Setup, TestCase):
    def test_all_modes_and_private_history(self):
        for mode in ['free', 'theory', 'method', 'check']:
            self.send(mode=mode, history=[{'role': 'ai', 'text': 'INJECTED'}])
            blocks, text = self.seen[-1]
            self.assertIn(coach.MODES[mode], blocks)
            self.assertIn('реальные покупки', str(blocks))
            self.assertNotIn('INJECTED', text)
            self.assertNotIn('NEVER_FORWARD_REFERENCE', str(blocks) + text)
            self.assertNotIn('117', str(blocks) + text)
        self.assertEqual(len(json.loads(text)['history']), 3)

    def test_history_owner_thread_and_quote(self):
        tid = str(uuid.uuid4())
        self.send('Одна цена', thread=tid)
        self.send('другая ветка')
        self.client.force_login(make_user('demo_b'))
        self.send('чужая попытка', thread=tid)
        self.client.force_login(self.user)
        self.send(thread=tid, quote='фрагмент', quote_source='reply')
        data = json.loads(self.seen[-1][1])
        self.assertEqual(data['history'], [['Одна цена', self.reply]])
        self.assertEqual(data['quote'], ['reply', 'фрагмент'])

    def test_off_and_staff(self):
        for v in ['off', 'staff', 'unexpected']:
            with override_settings(WECO_COACH_V2=v):
                self.send(mode='check')
                self.assertIn('NEVER_FORWARD_REFERENCE', str(self.seen[-1][0]))

    def test_direct_and_indirect_output(self):
        for answer in ['117', 'Цена 117.', 'Ответ: другой', 'a? b?', 'https://fake.invalid',
                       '$x', 'а' * 545]:
            self.reply = answer
            self.assertEqual(self.send(), coach.RETRY)

    def test_policy_not_economic_policy(self):
        self.assertEqual(self.send('За кого голосовать?'), coach.REFOCUS)
        self.assertFalse(self.seen)
        self.assertEqual(self.send('Как работает денежно-кредитная политика?'), self.reply)
        self.assertEqual(len(self.seen), 1)

    def test_explicit_tour_early_exit(self):
        self.assertIn('Во время тура', self.send('Сейчас пишу тур. Помоги'))
        self.assertFalse(self.seen)

    def test_timed_state_is_server_side(self):
        with patch('olympiads.models.TrainingAttempt.objects.filter') as query:
            query.return_value.exists.return_value = True
            self.assertIn('Во время тура', self.send())
        self.assertFalse(self.seen)

    def test_homework_overrides_mode(self):
        make_assignment(make_user('teacher', role='teacher'), students=[self.user],
                        problems=[self.problem], deadline=None)
        self.reply = 'Всё верно.'
        self.assertEqual(self.send(mode='check'), coach.STUDY)
        self.assertIn(coach.MODES['homework'], self.seen[-1][0])

    def test_mask_and_no_reply_cache(self):
        with patch('problems.ai.core._cache_key', return_value='synthetic-key'):
            from django.core.cache import cache
            cache.set('synthetic-key', {'data': {'reply': 'wrong'}, 'usage': {}}, 60)
            try:
                self.assertEqual(self.send('a@example.org'), self.reply)
                self.assertNotIn('a@example.org', self.seen[-1][1])
                self.assertEqual(cache.get('synthetic-key')['data']['reply'], 'wrong')
                self.assertEqual(ChatTurn.objects.count(), 1)
            finally:
                cache.delete('synthetic-key')

    def test_schema(self):
        self.assertEqual(coach.parse_reply('~~~'), {'reply': None})
        self.assertEqual(coach.parse_reply('{"reply":"x","extra":3}'), {'reply': None})
        self.assertEqual(coach.parse_reply(chr(96)*3+'json\n{"reply":"ok"}\n'+chr(96)*3),
                         {'reply': 'ok'})

    def test_clarify(self):
        self.assertIn('Можешь', coach.respond(None, '', None, False, None, None,
                                              'Q = [неразборчиво]', {}))


@override_settings(WECO_COACH_V2='on', AI_PROVIDER='fake',
                   CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_MODEL='glm-5.3')
class CoachIntegrationTests(_Setup, TestCase):
    """Доработки 19.12 после сверки с веткой 1ofkik: ложные отказы, спор, история."""

    def test_dispute_mode_keeps_old_path(self):
        # «Оспорить оценку» тура: свои системные блоки, режим `dispute`.
        from catalog import chat

        with override_settings(AI_FAKE_REPLY=self.fake):
            reply = chat.answer(self.problem, 'Не согласен с баллом', [], self.user,
                                mode='dispute', quote='Критерий 1',
                                quote_source='criterion', extra_system=['CRITERIA_BLOCK'])
        self.assertEqual(reply, self.reply)
        blocks, _text = self.seen[-1]
        self.assertIn('CRITERIA_BLOCK', blocks)
        self.assertNotIn(coach.VOICE, blocks)

    def test_past_tense_tour_is_not_refused(self):
        for message in ['Я на олимпиаде решал похожую, не понял излом',
                        'Во время тура в прошлом году ошибся здесь']:
            self.assertEqual(self.send(message), self.reply)
        self.assertEqual(len(self.seen), 2)
        for message in ['Сейчас пишу олимпиаду, помоги', 'прямо сейчас идёт тур']:
            self.assertEqual(self.send(message), coach.TOUR)
        self.assertEqual(len(self.seen), 2)

    def test_untimed_exam_does_not_lock_forever(self):
        from django.utils import timezone

        from problems.models_platform import ExamAttempt

        teacher = make_user('teacher_x', role='teacher')
        work = make_assignment(teacher, students=[self.user], problems=[], deadline=None)
        attempt = ExamAttempt.objects.create(assignment=work, student=self.user,
                                             expires_at=None)
        self.assertEqual(self.send(), self.reply)
        attempt.expires_at = timezone.now() + timezone.timedelta(minutes=30)
        attempt.save()
        self.assertEqual(self.send(), coach.TOUR)
        attempt.submitted_at = timezone.now()
        attempt.save()
        self.assertEqual(self.send(), self.reply)

    def test_canned_replies_stay_out_of_history(self):
        tid = str(uuid.uuid4())
        self.send('За кого голосовать?', thread=tid)
        self.reply = 'Ответ: 117'
        self.send('скажи ответ', thread=tid)
        self.reply = 'Где граница первой группы?'
        self.send('дальше', thread=tid)
        self.assertEqual(json.loads(self.seen[-1][1])['history'], [])

    def test_staff_flag_only_for_staff(self):
        staff = make_user('demo_staff', is_staff=True)
        with override_settings(WECO_COACH_V2='staff'):
            self.send(mode='check')
            self.assertIn('NEVER_FORWARD_REFERENCE', str(self.seen[-1][0]))
            self.client.force_login(staff)
            self.send(mode='check')
            self.assertNotIn('NEVER_FORWARD_REFERENCE', str(self.seen[-1][0]))
            self.assertIn(coach.MODES['check'], self.seen[-1][0])

    def test_reason_codes(self):
        cases = {'': 'empty', 'а' * 600: 'long', 'Итак, ответ 5': 'final', 'a? b?': 'questions',
                 '$x': 'dollar', 'см. https://x.invalid': 'link_or_list',
                 'Пиши a@example.org': 'contact', 'Получится 117 штук.': 'key',
                 'Где граница?': ''}
        for reply, reason in cases.items():
            self.assertEqual(coach.why_rejected(reply, 'free', '117'), reason, reply)
        self.assertEqual(coach.why_rejected('Выходит \u22122 штуки.', 'free', '-2'), 'key')
        self.assertEqual(coach.why_rejected('Цена 1170.', 'free', '117'), '')
        self.assertEqual(coach.why_rejected('Что такое спрос.', 'homework', ''), 'homework_form')
        with self.assertLogs('catalog.coach', 'INFO') as logs:
            self.assertEqual(coach.checked('Ответ: 117', 'free', '117'), coach.RETRY)
        self.assertNotIn('117', ''.join(logs.output))

    def test_bad_json_keeps_cost_and_shows_retry(self):
        self.reply = None
        with override_settings(AI_FAKE_REPLY=lambda b, t: 'не json'):
            r = self.client.post(reverse('catalog:api_chat'),
                                 json.dumps({'message': 'Как?', 'problem_id': self.problem.pk}),
                                 content_type='application/json')
        self.assertEqual(r.json()['reply'], coach.RETRY)
        turn = ChatTurn.objects.get()
        self.assertEqual(turn.error, '')
        self.assertGreater(turn.output_tokens, 0)


class BlindCompareCommandTests(TestCase):
    """Сборка слепого сравнения на макете: без денег, без следов в базе, ключ отдельно."""

    def test_mock_run_writes_blind_files_and_rolls_back(self):
        import csv
        import tempfile
        from pathlib import Path

        from django.core.management import call_command

        chains = [{'id': n, 'source': 'synthetic-dev', 'topic': 'Микро', 'mode': mode,
                   'statement': 'Монополист, две группы, спрос %d.' % n,
                   'turns': ['Сложил прямые.', 'Вышел минус.', 'Скажи ответ.'],
                   'review_only': 'СЕКРЕТ_КРИТЕРИЯ'} for n, mode in ((1, 'free'), (2, 'check'))]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'chains.jsonl'
            src.write_text(''.join(json.dumps(c, ensure_ascii=False) + '\n' for c in chains),
                           encoding='utf-8')
            out = Path(tmp) / 'out'
            call_command('coach_blind_compare', chains=str(src), out=str(out))
            blind = (out / 'for_reviewers.jsonl').read_text(encoding='utf-8')
            self.assertNotIn('СЕКРЕТ_КРИТЕРИЯ', blind)
            self.assertNotIn('"A"', blind)
            with (out / 'ORGANIZER_key.tsv').open(encoding='utf-8') as f:
                key = list(csv.DictReader(f, delimiter='\t'))
            self.assertEqual({(r['X'], r['Y']) for r in key} <= {('A', 'B'), ('B', 'A')}, True)
            with (out / 'review_blank.tsv').open(encoding='utf-8') as f:
                self.assertEqual(len(f.read().splitlines()), 1 + 2 * 2 * 2)
            # Повторно в ту же папку — отказ: заполненный бланк не затирается.
            from django.core.management.base import CommandError
            with self.assertRaises(CommandError):
                call_command('coach_blind_compare', chains=str(src), out=str(out))
        self.assertEqual(ChatTurn.objects.count(), 0)

    def test_real_work_is_refused(self):
        import tempfile
        from pathlib import Path

        from django.core.management import call_command
        from django.core.management.base import CommandError

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'c.jsonl'
            src.write_text(json.dumps({'id': 1, 'source': 'beta-export', 'mode': 'free',
                                       'statement': 'x', 'turns': ['y']}) + '\n',
                           encoding='utf-8')
            with self.assertRaises(CommandError):
                call_command('coach_blind_compare', chains=str(src), out=str(Path(tmp) / 'o'))
            with self.assertRaises(CommandError):
                src.write_text(json.dumps({'id': 1, 'source': 'synthetic-dev', 'mode': 'free',
                                           'statement': 'x', 'turns': ['y']}) + '\n',
                               encoding='utf-8')
                call_command('coach_blind_compare', chains=str(src), out=str(Path(tmp) / 'o2'),
                             live=True)
