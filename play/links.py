# -*- coding: utf-8 -*-
"""Ссылки, которыми делятся из мини-аппа.

Одна точка правды: куда ведёт «позвать друга». При включённом мини-аппе
(`PLAY_TG_MINIAPP`) — в Telegram, сразу на нужный экран через `startapp`;
иначе — на сайт. Префиксы параметра разбирает `play.views.home`.
"""
from urllib.parse import quote

from django.conf import settings
from django.urls import reverse

# параметр startapp → куда вести; параметр — только [A-Za-z0-9_-], до 64 знаков
START_ROUTES = {
    's': ('game:set_page', 'Набор Wecon Rush'),
    'fc': ('play:foodcourt_challenge', 'Вызов в Фудкорте'),
}


def miniapp_on():
    return bool(settings.PLAY_TG_MINIAPP and settings.TELEGRAM_BOT_USERNAME)


def share_link(request, prefix, code):
    """Ссылка для друга: в мини-апп или на сайт."""
    if miniapp_on():
        return 'https://t.me/%s?startapp=%s_%s' % (settings.TELEGRAM_BOT_USERNAME, prefix, code)
    name = START_ROUTES[prefix][0]
    return request.build_absolute_uri(reverse(name, args=[code]))


def telegram_share(url, text):
    """«Отправить в Telegram»: окно выбора чата с готовым текстом."""
    return 'https://t.me/share/url?url=%s&text=%s' % (quote(url, safe=''), quote(text, safe=''))


def route_start_param(param):
    """`s_ABC` → адрес экрана. Неизвестное — None (откроется главная)."""
    if not param or '_' not in param:
        return None
    prefix, _, code = param.partition('_')
    if prefix not in START_ROUTES or not code.isalnum() or len(code) > 16:
        return None
    return reverse(START_ROUTES[prefix][0], args=[code])
