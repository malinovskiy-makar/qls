# -*- coding: utf-8 -*-
"""`/teams/` — страница для координаторов сборных IEO.

Страница уходит в письмах людям вне сайта, поэтому проверяем три вещи:
она открывается гостю, в ней не осталось рабочих пометок и заглушек,
и таблица командного зачёта IEO 2026 в ней полная.
"""
import re

from django.contrib.staticfiles import finders
from django.test import TestCase, override_settings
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
        стили = re.findall(r'<style>(.*?)</style>', self.текст, re.S)
        # Собственный стиль страницы: рядом лежат стили токенов и окна cookie.
        [стиль] = [с for с in стили if '.hero-w' in с]
        self.assertEqual(re.findall(r'#[0-9a-fA-F]{6}\b', стиль), [])

    @override_settings(YANDEX_METRIKA_ID='12345')
    def test_счётчик_только_после_согласия(self):
        адрес = reverse('teams_landing')
        self.assertNotIn('mc.yandex', self.client.get(адрес).content.decode('utf-8'))
        self.client.cookies['weco_consent'] = 'all'
        self.assertIn('mc.yandex', self.client.get(адрес).content.decode('utf-8'))

    def test_окно_cookie_на_английском(self):
        окно = self.текст.split('id="cookie-bar"', 1)[1].split('<script', 1)[0]
        self.assertIn('Necessary only', окно)
        self.assertEqual(re.findall(r'[а-яё]+', окно, re.I), [])
        self.assertIn('data-cookie-settings>Cookie settings</button>', self.текст)

    def test_не_обещаем_общую_группу(self):
        """С 01.01.2027 каждую сборную готовим отдельно: следов прежней
        «одной международной группы» на странице быть не должно."""
        for след in ('Several', 'international group', 'same group',
                     'Individual seat', 'each country', 'another team'):
            self.assertNotIn(след, self.текст)

    def test_фото_на_месте(self):
        for файл in ('andrei', 'makar', 'together', 'cup'):
            self.assertIn(f'teams/{файл}', self.текст)

    def test_снимки_платформы_есть_для_обеих_тем(self):
        for экран in ('graph', 'problem', 'bank'):
            for тема in ('light', 'dark'):
                имя = f'teams/{экран}-{тема}.webp'
                self.assertIn(имя, self.текст)
                self.assertIsNotNone(finders.find(имя), имя)

    def test_расписание_гибкое(self):
        """Решение 01.01.2027: начать можно с февраля или позже, жёсткого
        старта 1 апреля и «восемнадцати недель» на странице нет."""
        self.assertIn('beginning of February', self.текст)
        for след in ('April to August', 'Eighteen weeks',
                     'starts on 1 April', 'session in January'):
            self.assertNotIn(след, self.текст)

    def test_история_мест_есть_у_каждой_сборной(self):
        """Имя без истории уронило бы блок «since 2023» на этой сборной."""
        имена = re.findall(r'\["([^"]+)",[\d.]+,[\d.]+\]', re.search(
            r'var TEAMS = \[(.*?)\]\.map\(', self.текст, re.S).group(1))
        история = dict(re.findall(r'"([^"]+)":\[(\d+,\d+,\d+)\]', re.search(
            r'var HIST=\{(.*?)\};', self.текст, re.S).group(1)))
        self.assertEqual(set(имена), set(история))
        for номер, сборных in enumerate((47, 51, 53)):
            for имя, места in история.items():
                self.assertLessEqual(int(места.split(',')[номер]), сборных, имя)

    def test_карта_тем_сходится_с_отчётом_ieo(self):
        """40 вопросов; средние 62,3 и 74,6 % — из отчёта IEO
        2026 (две смешанные темы в среднее по финансам не входят)."""
        блок = re.search(r'var TM=\[(.*?)\];', self.текст, re.S).group(1)
        темы = [(имя, float(доля), bool(финансы)) for имя, доля, финансы in
                re.findall(r"\['([^']+)',([\d.]+)(,1)?\]", блок)]
        self.assertEqual(len(темы), 40)
        финансы = [д for имя, д, ф in темы
                   if ф and имя not in ('Money and banking', 'Interest parity')]
        экономика = [д for _, д, ф in темы if not ф]
        self.assertEqual((len(финансы), len(экономика)), (13, 25))
        self.assertAlmostEqual(sum(финансы) / 13, 62.3, delta=0.06)
        self.assertAlmostEqual(sum(экономика) / 25, 74.6, delta=0.06)
