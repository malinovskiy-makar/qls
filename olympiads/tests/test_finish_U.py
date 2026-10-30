"""Добивка 31.10, У9: мелочи экранов после ревью — флаг ИИ, телефон и QR,
опрос «Всё ли нравится?», подписи класса, «Ближайшее» на главной."""
import json
import re

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from legal import consent
from olympiads import training_engine as engine
from olympiads.models import TrainingAttempt, TrainingCheck
from problems.models_legal import ConsentRecord

from . import night_fixtures as fx

User = get_user_model()
AI_WORDS = ('проверяет ИИ', 'Оспорить оценку', 'Проверено ИИ', 'проверено ИИ', 'ИИ проверит')


def visible(html):
    """Что видит человек: без <style>, <script> и HTML-комментариев (в стилях
    раздела есть комментарий «Оспорить оценку» — на экран он не попадает)."""
    html = re.sub(r'(?s)<(style|script)\b.*?</\1>', ' ', html)
    return re.sub(r'(?s)<!--.*?-->', ' ', html)


@override_settings(OLYMPIADS_PUBLIC=True, AI_PROVIDER='fake', CATALOG_CHAT_PROVIDER='fake',
                   CATALOG_CHAT_VISION_MODEL='', OLYMPIAD_AI_CHECK=True)
class AiFlagTests(TestCase):
    """Флаг выключен — ни слова про ИИ и ни одной прежней проверки; включён — как было."""

    @classmethod
    def setUpTestData(cls):
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.variant = fx.kit(cls.olymp, cls.final, '2025/26', tour='2', tasks=2, score=4)
        cls.user = User.objects.create_user('pupil', password='x')
        for kind in (ConsentRecord.Kind.PD, ConsentRecord.Kind.AI):
            consent.grant(cls.user, kind, ConsentRecord.Source.GATE)

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user)
        self.client.post(self.url('training_start'), {'timer': '1'})
        items = engine.variant_items(self.variant)
        reply = json.dumps({'criteria': [
            {'code': 'K1', 'score': 2, 'verdict': 'ok', 'why': 'есть'},
            {'code': 'K2', 'score': 0, 'verdict': 'miss', 'why': 'нет'}],
            'summary': 'Частично.'}, ensure_ascii=False)
        data = {'solution_item_%d' % i.pk: 'решение %d' % n for n, i in enumerate(items)}
        with self.settings(AI_FAKE_REPLY=reply):
            self.client.post(self.url('training_finish'), data)
            for _ in items:
                self.client.post(self.url('training_check_next'), HTTP_X_REQUESTED_WITH='fetch')
        self.assertTrue(TrainingCheck.objects.filter(status='done').exists())

    def url(self, name):
        return reverse('olympiads:' + name, args=['vs', self.variant.pk])

    def pages(self):
        return {name: self.client.get(self.url(name)).content.decode()
                for name in ('training_intro', 'training_result')}

    def test_flag_on_shows_ai_check(self):
        html = visible(self.pages()['training_result'])
        self.assertIn('проверено ИИ по критериям жюри', html)
        self.assertIn('Оспорить оценку', html)

    def test_flag_off_has_no_ai_words_and_offers_jury_solution(self):
        with self.settings(OLYMPIAD_AI_CHECK=False):
            pages = self.pages()
            self.client.post(self.url('training_start'), {'timer': '0'})
            take = self.client.get(self.url('training_take')).content.decode()
            free = TrainingAttempt.objects.filter(with_timer=False).get()
            first = engine.variant_items(self.variant)[0]
            self.client.post(self.url('training_item_submit'), {'item_id': first.pk,
                                                         'solution_item_%d' % first.pk: 'моё решение'})
            done = self.client.get(self.url('training_take') + '?task=1').content.decode()
        for name, html in list(pages.items()) + [('take', take), ('take_done', done)]:
            for word in AI_WORDS:
                self.assertNotIn(word, visible(html), '{}: «{}»'.format(name, word))
        self.assertIn('Критерии жюри', pages['training_result'])
        self.assertIn('Разбор и критерии жюри', done)
        self.assertIsNone(free.submitted_at)


@override_settings(OLYMPIADS_PUBLIC=True)
class SmallScreenFixesTests(TestCase):
    """Опрос, подписи класса, «Ближайшее», календарь на телефоне, QR на сенсоре."""

    @classmethod
    def setUpTestData(cls):
        from olympiads.models import OlympiadEvent, current_academic_year
        cls.olymp = fx.olympiad('vs')
        cls.final = fx.stage(cls.olymp)
        cls.single = fx.kit(cls.olymp, cls.final, '2025/26', tour='1', grades=(11,))
        cls.shared = fx.kit(cls.olymp, cls.final, '2024/25', tour='1', grades=(10, 11))
        fx.kit(cls.olymp, cls.final, '2024/25', tour='1', grades=(9,))
        OlympiadEvent.objects.create(olympiad=cls.olymp, stage=cls.final, kind='stage',
                                     academic_year=current_academic_year(), date_status='awaiting',
                                     approx_text='Сроки объявят в приказе, обычно в марте–апреле')

    def test_pulse_is_off_on_tour_pages_only(self):
        detail = self.client.get(reverse('olympiads:detail', args=['vs'])).content.decode()
        self.assertIn('pulse-card-tpl', detail)
        self.client.post(reverse('olympiads:training_start', args=['vs', self.single.pk]),
                         {'timer': '0'})
        for name in ('training_intro', 'training_take'):
            response = self.client.get(reverse('olympiads:' + name, args=['vs', self.single.pk]))
            self.assertEqual(response.status_code, 200, name)
            self.assertNotIn('pulse-card-tpl', response.content.decode(), name)
        self.client.post(reverse('olympiads:training_finish', args=['vs', self.single.pk]))
        response = self.client.get(reverse('olympiads:training_result', args=['vs', self.single.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('pulse-card-tpl', response.content.decode())

    def test_single_grade_cell_has_no_grade_label_shared_has(self):
        from olympiads import navigator
        page = navigator.olympiad_page(self.olymp, None)
        labels = [c['grades_label'] for g in page['grids'] for r in g['rows'] for c in r['cells']
                  if not c['empty']] if 'grids' in page else None
        html = self.client.get(reverse('olympiads:detail', args=['vs']), {'grade': 11}).content.decode()
        self.assertIn('10–11 классы', html)
        self.assertNotIn('<span class="om-cell__k">11 класс</span>', html)
        self.assertTrue(labels is None or '11 класс' not in labels)

    def test_home_nearest_is_short(self):
        html = self.client.get(reverse('olympiads:list')).content.decode()
        self.assertIn('om-near">заключительный · обычно в марте–апреле<', html)
        self.assertNotIn('om-near">Сроки объявят', html)

    def test_calendar_has_phone_list(self):
        html = self.client.get(reverse('olympiads:calendar')).content.decode()
        self.assertIn('om-cal-list', html)
        self.assertIn('om-cal-li__mn meta">Март', html)

    def test_qr_hidden_on_phone_and_touch_rule_is_last(self):
        from django.template.loader import get_template
        css = get_template('olympiads/_screens_styles.html').template.source
        rule = css.rindex('@media (max-width: 720px), (hover: none) and (pointer: coarse)')
        self.assertGreater(rule, css.rindex('.om .om-qrway { display: flex'))
        self.assertIn('.om .om-qrway { display: none; }', css[rule:])
