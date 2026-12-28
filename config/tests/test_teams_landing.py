# -*- coding: utf-8 -*-
"""`/teams/` — страница для координаторов сборных IEO.

Страница уходит в письмах людям вне сайта, поэтому проверяем три вещи:
она открывается гостю, в ней не осталось рабочих пометок и заглушек,
и таблица командного зачёта IEO 2026 в ней полная.
"""
import re

from django.test import TestCase
from django.urls import reverse


class TeamsLandingTests(TestCase):

    def setUp(self):
        self.ответ = self.client.get(reverse('teams_landing'))
        self.текст = self.ответ.content.decode('utf-8')

    def test_открыта_гостю(self):
        self.assertEqual(self.ответ.status_code, 200)
        self.assertTemplateUsed(self.ответ, 'teams/landing.html')
        self.assertIn('lang="en"', self.текст)

    def test_нет_пометок_черновика_и_заглушек(self):
        for метка in ('data-todo', '@@', 'to be added', 'draft-pill',
                      'Черновик'):
            self.assertNotIn(метка, self.текст)

    def test_в_зачёте_все_56_сборных(self):
        блок = re.search(r'var TEAMS = \[(.*?)\]\.map\(', self.текст,
                         re.S).group(1)
        строки = re.findall(r'\["([^"]+)",([\d.]+),([\d.]+)\]', блок)
        self.assertEqual(len(строки), 56)
        # Экономика и финансы — из 150, кейс — из 50: так считает сама IEO.
        for название, экономика, кейс in строки:
            self.assertLessEqual(float(экономика), 150, название)
            self.assertLessEqual(float(кейс), 50, название)

    def test_цвета_идут_из_токенов_сайта(self):
        self.assertIn('--brand-mark', self.текст)   # пришло из _tokens.html
        стиль = self.текст.split('</style>')[-2]     # собственный стиль страницы
        стиль = стиль[стиль.rindex('<style>'):]
        self.assertIn('.hero-w', стиль)              # смотрим тот стиль
        self.assertEqual(re.findall(r'#[0-9a-fA-F]{6}\b', стиль), [])

    def test_счётчика_на_странице_нет(self):
        # Окна cookie здесь нет, значит и Метрике появляться нельзя.
        self.assertNotIn('mc.yandex', self.текст)
