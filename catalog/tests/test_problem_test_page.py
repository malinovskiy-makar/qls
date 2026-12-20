"""Фаза 7.3: экран теста — плитки, состояния, кнопки по правилу нуля."""
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from problems.models import Hint, ProblemPart
from problems.tests.factories import make_problem, make_topic, make_user


def _parts(problem, labels):
    for i, label in enumerate(labels, start=1):
        ProblemPart.objects.create(problem=problem, label=label,
                                   statement='Вариант %s про эластичность' % label, order=i)


class TestPageTests(TestCase):
    def setUp(self):
        self.topic = make_topic('Монополия и ценовая дискриминация')
        self.p = make_problem('Выберите верные утверждения о дискриминации.',
                              problem_type='тест: все верные', answer='аб', topic=self.topic,
                              solution='Первая степень: каждому своя цена, поэтому а и б верны.')
        _parts(self.p, 'абвг')
        self.url = reverse('catalog:problem_detail', args=[self.p.pk])

    def test_playable_test_has_tiles_rule_and_one_reveal_button(self):
        html = self.client.get(self.url).content.decode()
        main = html.split('<main')[1]
        self.assertIn('id="tq"', main)
        self.assertEqual(main.count('aria-pressed="false"'), 4)
        self.assertIn('data-l="г"', main)
        self.assertIn('верных может быть несколько: отметьте все', main)
        self.assertIn('<kbd>1</kbd>–<kbd>4</kbd>', main)
        self.assertIn('id="check-btn" disabled', main)
        # «Показать ответ» — одна кнопка в строке теста и ступень лестницы помощи (README §4–§5).
        centre = main.split('id="stol-help"')[0]
        self.assertEqual(centre.count('Показать ответ'), 1)
        self.assertIn('data-step="reveal"', main.split('id="stol-help"')[1])
        # «Почему так» — решение теста: гостю его нет, вошедшему есть (ADR 0129).
        self.assertNotIn('id="expl"', main)
        self.client.force_login(make_user('tiles_reader'))
        signed = self.client.get(self.url).content.decode().split('<main')[1]
        self.assertIn('Почему так', signed)
        self.assertIn('каждому своя цена', signed)
        for absent in ('id="sol-btn"', 'id="sv"', 'id="sv-text"', 'id="sol-confirm"',
                       '<ol class="parts">', 'id="chk-holder"', 'Ещё тест по этой теме',
                       'Спросить ИИ, почему так', 'решают верно'):
            self.assertNotIn(absent, main)
        self.assertIn('"multi": true', html)
        self.assertIn('"labels": ["а", "б", "в", "г"]', html)
        self.assertIn('"checkUrl": "/catalog/api/test-check/%d/"' % self.p.pk, html)

    def test_single_choice_rule_and_config(self):
        one = make_problem('Один верный.', problem_type='тест: один ответ', answer='б')
        _parts(one, 'абв')
        html = self.client.get(reverse('catalog:problem_detail', args=[one.pk])).content.decode()
        # Правило над вариантами — только у теста с несколькими верными (README §5).
        self.assertNotIn('class="tq-rule"', html)
        self.assertIn('"multi": false', html)
        self.assertIn('<b>Не то.</b> Попробуйте другой вариант', html)

    def test_more_test_link_only_with_another_test_by_topic(self):
        other = make_problem('Второй тест.', problem_type='тест: один ответ', answer='а', topic=self.topic)
        _parts(other, 'аб')
        html = self.client.get(self.url).content.decode()
        self.assertIn('Ещё тест по этой теме', html)
        self.assertIn('/catalog/random/?type=test&amp;topic=%d&amp;exclude=%d' % (self.topic.pk, self.p.pk), html)

    def test_stat_line_only_with_game_stat(self):
        with patch('catalog.views._game_stat', return_value={'percent': 64, 'attempts': 40}):
            html = self.client.get(self.url).content.decode()
        self.assertIn('class="tq-stat"', html)
        self.assertIn('решают верно <b>64 %</b>', html)
        self.assertNotIn('class="pd-stat"', html)

    def test_ask_why_button_needs_model_and_login(self):
        # Кнопка пишет в чат, поэтому зависит от поставщика чата (с 15.09.2026).
        with override_settings(CATALOG_CHAT_PROVIDER='fake'):
            self.assertNotIn('Спросить ИИ, почему так', self.client.get(self.url).content.decode())
            self.client.force_login(make_user('игрок'))
            html = self.client.get(self.url).content.decode()
        self.assertIn('id="ask-why" data-ask=""', html)

    def test_hint_button_lives_in_the_play_row(self):
        Hint.objects.create(problem=self.p, order=1, text='Вспомните определение.', reviewed=True)
        html = self.client.get(self.url).content.decode()
        # С S3 (18.09.2026) подсказка теста — в панели помощи, а не в строке игры.
        row = html.split('id="row-play"')[1].split('id="row-done"')[0]
        self.assertNotIn('id="hint-btn"', row)
        help_panel = html.split('<aside class="help-panel"')[1]
        self.assertIn('id="hint-btn"', help_panel)
        self.assertIn('1 из 1', help_panel)

    def test_test_without_game_is_an_ordinary_problem(self):
        numeric = make_problem('Сколько будет два плюс два?', problem_type='тест: числовой ответ',
                               answer='4', solution='Складываем.')
        html = self.client.get(reverse('catalog:problem_detail', args=[numeric.pk])).content.decode()
        main = html.split('<main')[1]
        for absent in ('id="tq"', 'Проверить', 'Показать ответ', 'aria-pressed', '"checkUrl"'):
            self.assertNotIn(absent, main)
        self.assertIn('data-step="sol"', main)
        self.assertIn('id="sol-btn"', main)
        outside = make_problem('Верные вне меток.', problem_type='тест: все верные', answer='бд')
        _parts(outside, 'абвг')
        html = self.client.get(reverse('catalog:problem_detail', args=[outside.pk])).content.decode()
        self.assertNotIn('id="tq"', html)
        self.assertIn('<ol class="parts">', html)
