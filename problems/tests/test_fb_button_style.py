# -*- coding: utf-8 -*-
"""Кнопки «Проблема или предложение» больше нет (19.12.2026, комментарии владельца).

Её место — пункт «Сообщить о проблеме» в меню профиля (`_nav.html`, `data-fb-open`);
на входе и регистрации плавающего круга нет вовсе. Прежние проверки порядка правил
кнопки (ночная сессия 15.09.2026) ушли вместе с кнопкой и файлом `_fb_btn_style.html`.
"""
from django.test import TestCase

from problems.models import User


class NoFeedbackButtonTests(TestCase):

    def test_no_button_for_guest(self):
        for url in ('/catalog/', '/game/', '/calc2/', '/login/', '/register/'):
            html = self.client.get(url).content.decode('utf-8')
            self.assertNotIn('class="fb-btn', html, url)
            self.assertNotIn('aria-label="Проблема или предложение"', html, url)

    def test_menu_item_opens_the_same_window(self):
        user = User.objects.create_user(username='fb_menu', password='fb-menu-2026', role='student')
        self.client.force_login(user)
        for url in ('/catalog/', '/student/', '/profile/'):
            html = self.client.get(url).content.decode('utf-8')
            menu = html.split('id="nav-menu"', 1)[1].split('</form>', 1)[0]
            self.assertIn('data-fb-open', menu, url)
            self.assertIn('Сообщить о проблеме', menu, url)
            # Окно (`_feedback.html`) ловит именно этот атрибут.
            self.assertIn("closest('.fb-btn, [data-fb-open]')", html, url)
