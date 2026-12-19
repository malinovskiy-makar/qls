"""Флаг VP_SECTION_PUBLIC (решение владельца 16.12.2026: тренажёр на бою спрятать).

Выключен — посетитель не видит раздела нигде: меню, карта сайта, экраны (404).
Персонал видит всё. Результаты по ссылке и начатые попытки живут: это ссылки людей.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from vp.tests.helpers import guest_attempt, make_published


@override_settings(VP_SECTION_PUBLIC=False)
class HiddenSectionTests(TestCase):
    def setUp(self):
        self.variant = make_published('vp-hidden')

    def test_screens_are_404_for_visitor(self):
        for url in (reverse('vp:index'), reverse('vp:variants'), reverse('vp:drill'),
                    reverse('vp:intro', args=[self.variant.slug])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_staff_still_sees_the_section(self):
        staff = get_user_model().objects.create_user('vpstaff', password='x', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('vp:index')).status_code, 200)

    def test_staff_has_no_menu_item_either(self):
        # 19.12.2026, «скрыть вп раздел»: шапка у персонала та же, что у всех.
        staff = get_user_model().objects.create_user('vpstaff2', password='x', is_staff=True)
        self.client.force_login(staff)
        self.assertNotIn('Тренажёр ВП', self.client.get('/catalog/').content.decode())

    def test_no_menu_item_and_no_sitemap_rows(self):
        html = self.client.get('/catalog/').content.decode()
        self.assertNotIn('Тренажёр ВП', html)
        sitemap = self.client.get('/sitemap.xml').content.decode()
        self.assertNotIn('/vp/', sitemap)

    def test_login_screen_does_not_advertise_the_tour(self):
        import datetime

        from problems.views_auth import _tour_phrase
        from vp import config as vp_config

        before_tour = vp_config.TOUR_DATES[vp_config.CURRENT_TOUR][1][0] - datetime.timedelta(days=1)
        self.assertEqual(_tour_phrase(today=before_tour), '')
        with self.settings(VP_SECTION_PUBLIC=True):
            self.assertTrue(_tour_phrase(today=before_tour))

    def test_result_link_still_opens(self):
        attempt = guest_attempt(self.client, self.variant)
        url = reverse('vp:result', args=[attempt.public_code])
        self.assertNotEqual(self.client.get(url).status_code, 404)


class OpenSectionByDefaultTests(TestCase):
    def test_menu_item_present_when_flag_is_on(self):
        self.assertIn('Тренажёр ВП', self.client.get('/catalog/').content.decode())
