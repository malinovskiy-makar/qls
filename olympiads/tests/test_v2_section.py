"""Новый вид раздела «Олимпиады» (флаг OLYMPIADS_V2, 19.12.2026).

Сторожит правки владельца с холста «Олимпиады: новый раздел, макеты»:
- в текстах нового вида нет разделителя «·»;
- пороги дипломов показываются только по данным из базы, иначе блока нет;
- в результате и в «Оспорить оценку» нет проверки человеком;
- календарь списком по месяцам и файл .ics только с подтверждёнными датами;
- проверка ИИ без критериев — только под своим флагом, эталонное решение не уходит.
"""
import datetime
import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from legal import consent
from olympiads import ai_check, design
from olympiads import training_engine as engine
from olympiads.models import (OlympiadEvent, OlympiadScore, TrainingAttempt,
                              TrainingCheck)
from problems.models_legal import ConsentRecord

from . import night_fixtures as fx

User = get_user_model()
V2 = dict(OLYMPIADS_PUBLIC=True, OLYMPIADS_V2=True)


def main_text(html):
    """Только содержимое <main>: шапка сайта вне раздела и не наша забота."""
    start = html.find('<main')
    return html[start:html.find('</main>', start)]


@override_settings(**V2)
class PagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vseros')
        cls.final = fx.stage(cls.olymp)
        cls.reg = fx.stage(cls.olymp, code='reg', order=3)
        cls.variant = fx.kit(cls.olymp, cls.reg, '2025/26', tour='', grades=(10,),
                             tasks=2, score=50)

    def test_list_detail_calendar_render_new_templates_without_dots(self):
        for url in (reverse('olympiads:list'), reverse('olympiads:detail', args=['vseros']),
                    reverse('olympiads:calendar')):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn('class="o2-body"', r.content.decode(), url)
            self.assertNotIn('·', main_text(r.content.decode()), url)

    def test_flag_off_keeps_old_templates(self):
        with self.settings(OLYMPIADS_V2=False):
            r = self.client.get(reverse('olympiads:list'))
        self.assertNotIn('class="o2-body"', r.content.decode())

    def test_diploma_block_only_with_real_scores(self):
        url = reverse('olympiads:detail', args=['vseros'])
        self.assertNotIn('Баллы на диплом', self.client.get(url).content.decode())
        OlympiadScore.objects.create(olympiad=self.olymp, stage=self.final, year=2026,
                                     grade=10, score_type=OlympiadScore.ScoreType.WINNER,
                                     value=80, max_value=100)
        self.assertIn('Баллы на диплом', self.client.get(url).content.decode())

    def test_pass_chart_has_no_caption_under_it(self):
        OlympiadScore.objects.create(olympiad=self.olymp, stage=self.reg, year=2026,
                                     grade=10, score_type=OlympiadScore.ScoreType.PASS_TO_FINAL,
                                     value=87, max_value=100)
        html = self.client.get(reverse('olympiads:detail', args=['vseros'])).content.decode()
        self.assertIn('Проходной на заключительный', html)
        self.assertNotIn('в процентах от максимума', main_text(html))


@override_settings(**V2)
class CalendarIcsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vp', name_short='Высшая проба')
        cls.final = fx.stage(cls.olymp)
        year = '2026/27'
        OlympiadEvent.objects.create(
            olympiad=cls.olymp, stage=cls.final, academic_year=year,
            kind=OlympiadEvent.Kind.STAGE, date_start=datetime.date(2027, 2, 5),
            date_status=OlympiadEvent.DateStatus.CONFIRMED)
        OlympiadEvent.objects.create(
            olympiad=cls.olymp, academic_year=year, kind=OlympiadEvent.Kind.RESULTS,
            approx_text='обычно в марте',
            date_status=OlympiadEvent.DateStatus.APPROX_LAST_YEAR)

    def test_ics_has_only_confirmed_dates(self):
        r = self.client.get(reverse('olympiads:calendar_ics') + '?season=2026/27')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r['Content-Type'].startswith('text/calendar'))
        self.assertIn('no-store', r.get('Cache-Control', ''))
        body = r.content.decode()
        self.assertEqual(body.count('BEGIN:VEVENT'), 1)
        self.assertIn('DTSTART;VALUE=DATE:20270205', body)
        self.assertIn('DTEND;VALUE=DATE:20270206', body)
        self.assertIn('SUMMARY:Высшая проба\\, заключительный этап', body)
        self.assertTrue(all(len(line.encode()) <= 75 for line in body.split('\r\n')))

    def test_ics_mine_for_user_without_stars_is_empty(self):
        self.client.force_login(User.objects.create_user('pupil', password='x'))
        r = self.client.get(reverse('olympiads:calendar_ics') + '?season=2026/27&mine=1')
        self.assertNotIn('BEGIN:VEVENT', r.content.decode())


@override_settings(AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake',
                   CATALOG_CHAT_VISION_MODEL='', OLYMPIAD_AI_CHECK=True, **V2)
class ResultTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.variant = fx.kit(cls.olymp, cls.final, '2025/26', tour='2', tasks=2, score=4)
        cls.user = User.objects.create_user('pupil', password='x')
        for kind in (ConsentRecord.Kind.PD, ConsentRecord.Kind.AI):
            consent.grant(cls.user, kind, ConsentRecord.Source.GATE)

    def url(self, name):
        return reverse('olympiads:' + name, args=['vs', self.variant.pk])

    def test_result_and_dispute_have_no_human_review(self):
        cache.clear()
        self.client.force_login(self.user)
        self.client.post(self.url('training_start'), {'timer': '1'})
        items = engine.variant_items(self.variant)
        reply = json.dumps({'criteria': [
            {'code': 'K1', 'score': 2, 'verdict': 'ok', 'why': 'есть'},
            {'code': 'K2', 'score': 0, 'verdict': 'miss', 'why': 'нет'}],
            'summary': 'Частично.'}, ensure_ascii=False)
        data = {'solution_item_%d' % i.pk: 'решение' for i in items}
        with self.settings(AI_FAKE_REPLY=reply):
            self.client.post(self.url('training_finish'), data)
            for _ in items:
                self.client.post(self.url('training_check_next'), HTTP_X_REQUESTED_WITH='fetch')
        check = TrainingCheck.objects.filter(status=TrainingCheck.Status.DONE).first()
        html = self.client.get(self.url('training_result') + '?dispute=%d' % check.problem_id
                               ).content.decode()
        self.assertIn('Оценка задания', html)
        self.assertNotIn('человек', main_text(html).lower())
        part = main_text(html).split('<script')[0]
        self.assertNotIn('·', part, part[max(0, part.find('·') - 200):part.find('·') + 50])


@override_settings(OLYMPIADS_PUBLIC=True)
class ResultExtrasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vseros')
        cls.reg = fx.stage(cls.olymp, code='reg', order=3)
        cls.one = fx.kit(cls.olymp, cls.reg, '2025/26', tour='', grades=(9,), tasks=1)
        cls.two = fx.kit(cls.olymp, cls.reg, '2025/26', tour='1', grades=(10,), tasks=1)
        fx.kit(cls.olymp, cls.reg, '2025/26', tour='2', grades=(10,), tasks=1)
        for grade, value in ((9, 78), (10, 87)):
            OlympiadScore.objects.create(
                olympiad=cls.olymp, stage=cls.reg, year=2026, grade=grade,
                score_type=OlympiadScore.ScoreType.PASS_TO_FINAL, value=value, max_value=100)

    def test_single_tour_compares_with_last_pass_score(self):
        res = design.result_extras(self.olymp, self.one, 60, 100)
        self.assertEqual((res['pct'], res['pass']['pct'], res['gap']), (60, 78, -18))
        self.assertEqual([b['year'] for b in res['bars']], [2026])

    def test_one_of_two_tours_gives_no_pass_mark(self):
        res = design.result_extras(self.olymp, self.two, 40, 50)
        self.assertIsNone(res['pass'])
        self.assertTrue(res['partial'])
        both = {'score': 90, 'max': 100, 'count': 2, 'terms': ''}
        res = design.result_extras(self.olymp, self.two, 40, 50, both)
        self.assertEqual((res['pct'], res['pass']['pct']), (90, 87))


class NoCriteriaPlanTests(TestCase):
    def test_without_flag_no_criteria_means_no_model(self):
        prob = fx.problem(solution='Только разбор, без критериев.')
        self.assertIsNone(ai_check.plan(prob, 10))

    @override_settings(OLYMPIAD_AI_NO_CRITERIA=True)
    def test_with_flag_approximate_and_no_reference_solution(self):
        prob = fx.problem(solution='СЕКРЕТНЫЙ РАЗБОР ЖЮРИ', answer='42')
        how = ai_check.plan(prob, 10)
        self.assertTrue(how['approximate'] and how['no_criteria'])
        self.assertEqual(how['maximum'], 10.0)
        prompt = ai_check.build_prompt(prob, [], how, 'мой ответ 41')
        self.assertIn(ai_check.NO_CRITERIA_NOTE, prompt)
        self.assertIn('42', prompt)
        self.assertNotIn('СЕКРЕТНЫЙ РАЗБОР', prompt)
        self.assertEqual(ai_check.validate({'score': 7.5, 'summary': 'Ориентировочно: да'}, how)
                         ['score'], 7.5)
        self.assertIsNone(ai_check.validate({'score': 11, 'summary': ''}, how))

    @override_settings(OLYMPIAD_AI_NO_CRITERIA=True)
    def test_unknown_maximum_still_no_model(self):
        self.assertIsNone(ai_check.plan(fx.problem(solution='Разбор'), None))


@override_settings(AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake', CATALOG_CHAT_VISION_MODEL='',
                   OLYMPIAD_AI_CHECK=True, OLYMPIAD_AI_NO_CRITERIA=True, **V2)
class NoCriteriaFlowTests(TestCase):
    """Без таймера: задание без критериев получает ориентировочный балл и подпись."""

    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.variant = fx.kit(cls.olymp, cls.final, '2025/26', tour='2', tasks=1, score=10,
                             criteria=False)
        cls.user = User.objects.create_user('pupil', password='x')
        for kind in (ConsentRecord.Kind.PD, ConsentRecord.Kind.AI):
            consent.grant(cls.user, kind, ConsentRecord.Source.GATE)

    def url(self, name):
        return reverse('olympiads:' + name, args=['vs', self.variant.pk])

    def test_free_mode_scores_approximately(self):
        cache.clear()
        self.client.force_login(self.user)
        self.client.post(self.url('training_start'), {'timer': '0'})
        attempt = TrainingAttempt.objects.get()
        item = engine.variant_items(self.variant)[0]
        reply = json.dumps({'score': 6.5, 'summary': 'Ориентировочно: ход верный.'},
                           ensure_ascii=False)
        with self.settings(AI_FAKE_REPLY=reply):
            self.client.post(self.url('training_item_submit'),
                             {'item_id': item.pk, 'solution_item_%d' % item.pk: 'решение'})
        check = TrainingCheck.objects.get(attempt=attempt)
        self.assertEqual((check.status, float(check.score), check.approximate), ('done', 6.5, True))
        self.client.post(self.url('training_finish'))
        html = self.client.get(self.url('training_result')).content.decode()
        self.assertIn('Официальных критериев нет, оценка ориентировочная', html)
