# -*- coding: utf-8 -*-
"""Мини-апп `/play/`: экраны, рамка Telegram, вызовы, проходной, фудкорт,
напоминания."""
import json
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from game.models import GameQuestion, GameResult, GameSet, make_code
from play import cutoff as cutoff_mod
from play import foodcourt as fc
from play import links, reminders
from play import shift as shift_mod
from play.cutoff import MSK
from problems.models import CutoffGuess, FoodcourtResult, PlayReminder, Problem, User

REF = json.loads((Path(__file__).parent / 'foodcourt_reference.json').read_text('utf-8'))


def make_questions(n):
    out = []
    for i in range(n):
        problem = Problem.objects.create(title='', statement='Вопрос %d' % i, answer='',
                                         problem_type='тест: один ответ', status='published')
        out.append(GameQuestion.objects.create(
            problem=problem, question_type='boolean', question='Вопрос %d?' % i,
            options=['Да', 'Нет'], correct_index=0, difficulty=2,
            topics=['Спрос и предложение'], lang='ru'))
    return out


class PagesTests(TestCase):
    """Все экраны открываются гостю и вошедшему, рамка Telegram разрешена."""

    def setUp(self):
        self.user = User.objects.create_user('pl_user', password='x' * 12)

    def test_all_pages_render(self):
        names = ['home', 'mistakes', 'cutoff', 'chances', 'shift', 'foodcourt', 'reminders']
        for logged in (False, True):
            if logged:
                self.client.force_login(self.user)
            for name in names:
                with self.subTest(name=name, logged=logged):
                    r = self.client.get(reverse('play:' + name))
                    self.assertEqual(r.status_code, 200)

    def test_frame_ancestors_allow_telegram_only(self):
        r = self.client.get(reverse('play:home'))
        self.assertNotIn('X-Frame-Options', r.headers)
        self.assertIn("frame-ancestors 'self' https://web.telegram.org",
                      r.headers['Content-Security-Policy'])

    def test_other_pages_still_deny_framing(self):
        r = self.client.get('/olympiads/')
        self.assertEqual(r.headers.get('X-Frame-Options'), 'DENY')

    def test_start_param_routes_to_screen(self):
        res = FoodcourtResult.objects.create(code='ABC123', seed=5, decisions=[], total=1)
        r = self.client.get(reverse('play:home') + '?tgWebAppStartParam=fc_' + res.code)
        self.assertRedirects(r, reverse('play:foodcourt_challenge', args=[res.code]))

    def test_bad_start_param_opens_home(self):
        for p in ('zz_ABC', 'fc_<x>', 'fc_' + 'A' * 40, 'nounderscore'):
            r = self.client.get(reverse('play:home') + '?tgWebAppStartParam=' + p)
            self.assertEqual(r.status_code, 200, p)

    def test_bridge_script_on_every_page(self):
        r = self.client.get('/olympiads/')
        self.assertContains(r, 'play/tg.js')


class LinksTests(TestCase):
    @override_settings(PLAY_TG_MINIAPP=False)
    def test_share_link_site_when_flag_off(self):
        req = mock.Mock(build_absolute_uri=lambda p: 'https://x' + p)
        self.assertEqual(links.share_link(req, 'fc', 'AB12'), 'https://x/play/foodcourt/c/AB12/')

    @override_settings(PLAY_TG_MINIAPP=True, TELEGRAM_BOT_USERNAME='wecobot')
    def test_share_link_miniapp_when_flag_on(self):
        self.assertEqual(links.share_link(None, 's', 'AB12'), 'https://t.me/wecobot?startapp=s_AB12')


class ChallengeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pl_author', password='x' * 12)
        qs = make_questions(3)
        self.result = GameResult.objects.create(
            code=make_code(), user=self.user, mode='blitz', score=420, correct_count=2,
            total_count=3, wrong_count=1,
            question_outcomes=[{'question_id': q.id, 'number': i + 1,
                                'outcome': 'wrong' if i == 0 else 'correct'}
                               for i, q in enumerate(qs)])
        self.qs = qs

    def test_challenge_builds_set_once(self):
        url = reverse('play:challenge', args=[self.result.code])
        self.client.force_login(self.user)
        r1 = self.client.post(url)
        r2 = self.client.post(url)
        self.assertEqual(r1.url, r2.url)
        gset = GameSet.objects.get(filter_snapshot__challenge_of=self.result.code)
        self.assertEqual(gset.question_ids, [q.id for q in self.qs])
        page = self.client.get(r1.url)
        self.assertContains(page, gset.code)
        self.assertContains(page, 't.me/share/url')

    def test_mistakes_collects_wrong_answers(self):
        self.client.force_login(self.user)
        page = self.client.get(reverse('play:mistakes'))
        self.assertContains(page, '1 вопр.')
        r = self.client.post(reverse('play:mistakes'), {'mode': 'blitz'})
        gset = GameSet.objects.get(filter_snapshot__mistakes_of=self.user.id)
        self.assertEqual(gset.question_ids, [self.qs[0].id])
        self.assertIn(gset.code, r.url)

    def test_mistakes_rejects_unknown_mode(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('play:mistakes'), {'mode': 'nope'})
        self.assertRedirects(r, reverse('play:mistakes'))


class CutoffTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pl_guess', password='x' * 12)
        self.contest = cutoff_mod.CONTESTS[cutoff_mod.CURRENT]

    def test_guest_cannot_guess(self):
        r = self.client.post(reverse('play:cutoff'), {'grade': 9, 'value': 50})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(CutoffGuess.objects.exists())

    def test_guess_saved_and_forecast_revealed_after(self):
        self.client.force_login(self.user)
        before = self.client.get(reverse('play:cutoff'))
        self.assertNotContains(before, 'твой 50, наш')
        with mock.patch.object(cutoff_mod, 'is_open', return_value=True):
            self.client.post(reverse('play:cutoff'), {'grade': 9, 'value': 50})
            self.client.post(reverse('play:cutoff'), {'grade': 9, 'value': 52})
        g = CutoffGuess.objects.get(user=self.user)
        self.assertEqual(g.value, 52)
        after = self.client.get(reverse('play:cutoff'))
        self.assertContains(after, '9 класс: твой 52, наш %d' % self.contest.our_forecast[9])
        self.assertNotContains(after, '10 класс: твой')

    def test_validation(self):
        self.client.force_login(self.user)
        with mock.patch.object(cutoff_mod, 'is_open', return_value=True):
            for data in ({'grade': 8, 'value': 50}, {'grade': 9, 'value': 101}, {'grade': 9, 'value': 'x'}):
                r = self.client.post(reverse('play:cutoff'), data)
                self.assertEqual(r.status_code, 200, data)
        self.assertFalse(CutoffGuess.objects.exists())

    def test_closed_after_deadline(self):
        self.assertTrue(cutoff_mod.is_open(self.contest, self.contest.deadline - timedelta(minutes=1)))
        self.assertFalse(cutoff_mod.is_open(self.contest, self.contest.deadline + timedelta(minutes=1)))
        self.client.force_login(self.user)
        with mock.patch.object(cutoff_mod, 'is_open', return_value=False):
            r = self.client.post(reverse('play:cutoff'), {'grade': 9, 'value': 50})
        self.assertContains(r, 'Приём прогнозов закрыт')
        self.assertFalse(CutoffGuess.objects.exists())

    def test_leaderboard_smallest_miss_then_earliest(self):
        other = User.objects.create_user('pl_guess2', password='x' * 12)
        third = User.objects.create_user('pl_guess3', password='x' * 12)
        CutoffGuess.objects.create(user=self.user, contest=self.contest.code, grade=9, value=60)
        CutoffGuess.objects.create(user=other, contest=self.contest.code, grade=9, value=50)
        CutoffGuess.objects.create(user=third, contest=self.contest.code, grade=9, value=54)
        contest = cutoff_mod.Contest(**{**self.contest.__dict__, 'actual': {9: 55}})
        board = cutoff_mod.leaderboard(contest, 9)
        self.assertEqual([b['user'] for b in board], [third, self.user, other])

    def test_past_data_matches_orders(self):
        # Сверено с приказами ДОНМ (срез data.csv 2026-12): последние два года.
        self.assertEqual(cutoff_mod.MOSCOW_MUN_TO_REG[2026], {9: 46, 10: 74, 11: 69})
        self.assertEqual(cutoff_mod.MOSCOW_MUN_TO_REG[2025], {9: 59, 10: 63, 11: 67})
        self.assertEqual(self.contest.deadline, datetime(2026, 12, 24, 23, 59, tzinfo=MSK))


class ChancesTests(TestCase):
    def test_counts_years(self):
        res = cutoff_mod.chances(60, 9)
        self.assertEqual((res['passed'], res['total']), (3, 5))   # 46, 55, 59 ≤ 60

    def test_page(self):
        r = self.client.get(reverse('play:chances'), {'grade': 11, 'score': 68})
        self.assertContains(r, 'Прошёл бы в 2 из 5 лет')
        r = self.client.get(reverse('play:chances'), {'grade': 'x', 'score': 500})
        self.assertNotContains(r, 'Прошёл бы')


class ShiftTests(TestCase):
    def test_scenarios_well_formed(self):
        ids = [s['id'] for s in shift_mod.SCENARIOS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 20)
        for s in shift_mod.SCENARIOS:
            self.assertIn(s['curve'], ('D', 'S'))
            self.assertIn(s['dir'], (1, -1))
            for k in ('market', 'news', 'why'):
                self.assertTrue(s[k].strip(), (s['id'], k))

    def test_page_embeds_scenarios(self):
        r = self.client.get(reverse('play:shift'))
        self.assertContains(r, 'id="sh-data"')
        self.assertContains(r, 'play/shift.js')


class FoodcourtEngineTests(TestCase):
    """Сервер считает так же, как браузер: эталон посчитан foodcourt.js."""

    def test_matches_browser_engine(self):
        for f in REF['festivals']:
            with self.subTest(seed=f['seed']):
                r = fc.play(f['seed'], REF['decisions'])
                self.assertEqual(r['totals'], f['totals'])
                self.assertEqual([b['s'] for b in r['bots']], f['styles'])

    def test_js_round_half_up(self):
        self.assertEqual(fc.js_round(2.5), 3)
        self.assertEqual(fc.js_round(3.5), 4)

    def test_valid_decisions(self):
        ok = [{'loc': 0, 'p': 1, 'q': 0}, {'loc': 1, 'p': 12, 'q': 15}, {'loc': 0, 'p': 5, 'q': 5}]
        self.assertEqual(fc.valid_decisions(ok), ok)
        for bad in (None, ok[:2], ok + ok[:1], [{'loc': 2, 'p': 5, 'q': 5}] + ok[1:],
                    [{'loc': 0, 'p': 13, 'q': 5}] + ok[1:], [{'loc': 0, 'p': 5, 'q': 16}] + ok[1:],
                    ['x'] + ok[1:], [{'loc': 'a', 'p': 5, 'q': 5}] + ok[1:]):
            self.assertIsNone(fc.valid_decisions(bad), bad)

    def test_daily_seed(self):
        self.assertEqual(fc.daily_seed(date(2026, 12, 1)), 1000)
        self.assertEqual(fc.daily_seed(date(2026, 12, 18)), 1017)


class FoodcourtSaveTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pl_fc', password='x' * 12)
        self.url = reverse('play:foodcourt_save')

    def post(self, body):
        return self.client.post(self.url, json.dumps(body), content_type='application/json')

    def test_server_recomputes_total(self):
        f = REF['festivals'][0]
        self.client.force_login(self.user)
        r = self.post({'seed': f['seed'], 'decisions': REF['decisions'], 'total': 99999})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data['total'], f['totals']['me'])
        obj = FoodcourtResult.objects.get(code=data['code'])
        self.assertEqual((obj.user, obj.total), (self.user, f['totals']['me']))
        self.assertTrue(data['ranked'])
        self.assertEqual(data['board'][0]['name'], self.user.username)

    def test_guest_saved_but_not_ranked(self):
        f = REF['festivals'][1]
        data = self.post({'seed': f['seed'], 'decisions': REF['decisions']}).json()
        self.assertFalse(data['ranked'])
        self.assertEqual(data['board'], [])
        self.assertIsNone(FoodcourtResult.objects.get(code=data['code']).user)

    def test_guest_limit(self):
        f = REF['festivals'][1]
        with mock.patch('play.views.FC_GUEST_SAVES_PER_DAY', 2):
            codes = [self.post({'seed': f['seed'], 'decisions': REF['decisions']}).status_code
                     for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])

    def test_bad_input(self):
        for body in ({}, {'seed': 'x', 'decisions': REF['decisions']},
                     {'seed': 0, 'decisions': REF['decisions']}, {'seed': 5, 'decisions': []}):
            self.assertEqual(self.post(body).status_code, 400, body)
        self.assertEqual(self.client.post(self.url, 'не json', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_board_best_per_user(self):
        other = User.objects.create_user('pl_fc2', password='x' * 12)
        for u, t in ((self.user, 10), (self.user, 30), (other, 20)):
            FoodcourtResult.objects.create(code=make_code(), user=u, seed=7, decisions=[], total=t)
        from play.views import _fc_board
        board = _fc_board(7, self.user)
        self.assertEqual([(b['name'], b['total'], b['me']) for b in board],
                         [('pl_fc', 30, True), ('pl_fc2', 20, False)])

    def test_challenge_page_and_link(self):
        f = REF['festivals'][2]
        self.client.force_login(self.user)
        code = self.post({'seed': f['seed'], 'decisions': REF['decisions']}).json()['code']
        self.client.logout()
        r = self.client.get(reverse('play:foodcourt_challenge', args=[code]))
        self.assertEqual(r.status_code, 200)
        cfg = r.context['cfg']
        self.assertEqual((cfg['seed'], cfg['against']['total']), (f['seed'], f['totals']['me']))
        data = self.post({'seed': f['seed'], 'decisions': REF['decisions'], 'against': code}).json()
        self.assertEqual(FoodcourtResult.objects.get(code=data['code']).against.code, code)
        self.assertEqual(self.client.get(reverse('play:foodcourt_challenge', args=['NOPE'])).status_code, 404)


class RemindersTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pl_rem', password='x' * 12)

    def test_bot_slug_in_sync(self):
        from vp import bot
        self.assertEqual(bot.PLAY_LINK_SLUG, reminders.LINK_SLUG)

    def test_save_preferences(self):
        self.client.force_login(self.user)
        self.client.post(reverse('play:reminders'), {'daily': '1'})
        pref = PlayReminder.objects.get(user=self.user)
        self.assertEqual((pref.daily, pref.olympiads), (True, False))

    @override_settings(TELEGRAM_BOT_TOKEN='t', TELEGRAM_BOT_USERNAME='wecobot',
                       TELEGRAM_WEBHOOK_SECRET='s', VP_WALL_TG_ENABLED=True)
    def test_link_issues_token_with_play_slug(self):
        from vp.models import VPTelegramToken
        self.client.force_login(self.user)
        r = self.client.post(reverse('play:reminders'), {'action': 'link'})
        self.assertContains(r, 'https://t.me/wecobot?start=')
        self.assertEqual(VPTelegramToken.objects.get(user=self.user).slug, reminders.LINK_SLUG)

    def test_bot_start_with_play_token_links_without_wall(self):
        from vp import bot
        from vp.models import VPTelegramLink, VPTelegramToken, VPWall
        VPTelegramToken.objects.create(user=self.user, token_hash=bot.token_hash('code1'),
                                       slug=reminders.LINK_SLUG)
        sent = []
        with mock.patch.object(bot, '_send', lambda chat, text, kb=None: sent.append(text)), \
                mock.patch.object(bot, 'check_link') as check:
            bot._start(42, {'id': 777, 'username': 'kid'}, 'code1')
        check.assert_not_called()
        self.assertEqual(VPTelegramLink.objects.get(user=self.user).tg_user_id, 777)
        self.assertFalse(VPWall.objects.filter(user=self.user).exists())
        self.assertEqual(sent, [bot.PLAY_LINKED])

    def test_command_dry_run_and_send(self):
        from vp.models import VPTelegramLink
        VPTelegramLink.objects.create(user=self.user, tg_user_id=777)
        PlayReminder.objects.create(user=self.user, daily=True)
        out = StringIO()
        call_command('play_reminders', stdout=out)
        self.assertIn('%s: 1 сообщ.' % self.user.id, out.getvalue())
        calls = []
        with mock.patch('vp.telegram.enabled', return_value=True), \
                mock.patch('vp.telegram.call', lambda m, **p: calls.append((m, p))):
            call_command('play_reminders', '--send', stdout=StringIO())
            call_command('play_reminders', '--send', stdout=StringIO())
        self.assertEqual(len(calls), 1, 'вызов дня — не чаще раза в день')
        self.assertEqual(calls[0][1]['chat_id'], 777)

    def test_no_link_no_message(self):
        PlayReminder.objects.create(user=self.user, daily=True)
        calls = []
        with mock.patch('vp.telegram.enabled', return_value=True), \
                mock.patch('vp.telegram.call', lambda m, **p: calls.append(m)):
            call_command('play_reminders', '--send', stdout=StringIO())
        self.assertEqual(calls, [])

    def test_event_texts(self):
        from olympiads.models import Olympiad, OlympiadEvent, OlympiadFollow
        today = date(2027, 1, 10)
        o = Olympiad.objects.create(slug='testo', name_short='Тест', name_full='Тестовая',
                                    is_published=True)
        OlympiadFollow.objects.create(user=self.user, olympiad=o)
        for d in (1, 3, 7):
            OlympiadEvent.objects.create(olympiad=o, academic_year='2026/27', kind='stage',
                                         date_start=today + timedelta(days=d),
                                         date_status='confirmed')
        texts = reminders.event_texts(self.user, today)
        self.assertEqual(len(texts), 2)
        self.assertTrue(texts[0].startswith('Завтра: Тест'))
