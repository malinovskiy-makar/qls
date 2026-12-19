# -*- coding: utf-8 -*-
"""Новогодняя тема (19.12.2026): снег на эмблеме главной и кнопка снегопада.

Сезон решает `newyear_on`: настройка NEWYEAR_THEME (auto / on / off), при
auto — с 20 декабря по 14 января. Вне сезона разметка сайта не меняется.
"""
from datetime import date

from django.test import TestCase, override_settings

from config.context_processors import newyear_on


class SeasonTests(TestCase):
    def test_auto_window(self):
        with override_settings(NEWYEAR_THEME='auto'):
            self.assertFalse(newyear_on(date(2026, 12, 19)))
            self.assertTrue(newyear_on(date(2026, 12, 20)))
            self.assertTrue(newyear_on(date(2026, 12, 31)))
            self.assertTrue(newyear_on(date(2027, 1, 1)))
            self.assertTrue(newyear_on(date(2027, 1, 14)))
            self.assertFalse(newyear_on(date(2027, 1, 15)))
            self.assertFalse(newyear_on(date(2027, 7, 1)))

    def test_forced(self):
        with override_settings(NEWYEAR_THEME='on'):
            self.assertTrue(newyear_on(date(2027, 7, 1)))
        with override_settings(NEWYEAR_THEME='off'):
            self.assertFalse(newyear_on(date(2026, 12, 25)))


class MarkupTests(TestCase):
    def test_on_home_has_snow_and_button(self):
        with override_settings(NEWYEAR_THEME='on'):
            html = self.client.get('/').content.decode()
        self.assertIn('class="w-snow"', html)
        self.assertIn('id="snow-toggle"', html)
        self.assertIn('snow.js', html)
        # Снегопад по умолчанию выключен — кнопка не нажата.
        self.assertIn('aria-pressed="false"', html)

    def test_off_no_trace(self):
        with override_settings(NEWYEAR_THEME='off'):
            html = self.client.get('/').content.decode()
        self.assertNotIn('w-snow', html)
        self.assertNotIn('snow-toggle', html)
        self.assertNotIn('snow.js', html)

    def test_snow_only_on_home_emblem(self):
        """На мелких знаках (вход, онбординг) снега нет: его там не видно."""
        with override_settings(NEWYEAR_THEME='on'):
            html = self.client.get('/login/').content.decode()
        self.assertNotIn('class="w-snow"', html)
