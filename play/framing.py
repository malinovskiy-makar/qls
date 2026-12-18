# -*- coding: utf-8 -*-
"""Пустить страницы мини-аппа во фрейм Telegram Web.

Телефонные и настольные клиенты Telegram открывают мини-апп в своём окне,
фрейма там нет, и `X-Frame-Options: DENY` им не мешает. Но Telegram Web
(web.telegram.org) показывает мини-апп внутри iframe — и там DENY оставил бы
пустой экран. Поэтому только у страниц `/play/` фрейм разрешён одному
адресу: самому сайту и web.telegram.org. Остальной сайт остаётся под DENY
(ADR 0013).

⚠️ Во фрейме Telegram Web куки сайта с `SameSite=Lax` не уходят (фрейм
чужого сайта), так что там человек всегда гость. В телефонном клиенте
ограничения нет.
"""
from functools import wraps

from django.conf import settings
from django.views.decorators.clickjacking import xframe_options_exempt

from config import security_headers as sh

TELEGRAM_WEB = 'https://web.telegram.org'
FRAME_ANCESTORS = "frame-ancestors 'self' %s" % TELEGRAM_WEB


def _report_only():
    """Та же политика в режиме отчёта, только с нашим frame-ancestors."""
    base = sh.CSP_REPORT_ONLY_METRIKA if settings.YANDEX_METRIKA_ID else sh.CSP_REPORT_ONLY
    return '; '.join(FRAME_ANCESTORS if part.startswith('frame-ancestors') else part
                     for part in base.split('; '))


def telegram_frame_ok(view):
    """Декоратор вьюхи: можно открыть во фрейме Telegram Web, больше нигде."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        # Боевая (не отчётная) политика ровно из одной директивы: кто может
        # встраивать страницу. Остальная политика сайта — в режиме отчёта.
        response['Content-Security-Policy'] = FRAME_ANCESTORS
        response['Content-Security-Policy-Report-Only'] = _report_only()
        return response
    return xframe_options_exempt(wrapped)
