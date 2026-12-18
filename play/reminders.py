# -*- coding: utf-8 -*-
"""Напоминания от бота: вызов дня и туры «Моих олимпиад».

Адрес — существующая привязка `vp.VPTelegramLink` (привязка — не вход,
docs/VP.md). Отправляет только команда `play_reminders` по таймеру; веб-
запросы в Telegram не ходят. Каждое сообщение — по согласию, которое
человек включил сам на `/play/reminders/`.
"""
from datetime import timedelta

from django.urls import reverse

from catalog import seo

from game import daily as daily_mod
from olympiads.models import OlympiadEvent, OlympiadFollow

#: Код привязки с этой меткой бот понимает как «напоминания мини-аппа»,
#: а не как стену варианта ВП (`vp/bot.py::_start`).
LINK_SLUG = 'play-reminders'
#: За сколько дней до события напоминать.
AHEAD_DAYS = (7, 1)

TEXTS = {
    'daily': 'Новый вызов дня в Wecon Rush уже ждёт. Серия: {streak}. {url}',
    'daily_no_streak': 'Новый вызов дня в Wecon Rush уже ждёт. {url}',
    'event': '{when}: {olympiad} — {kind}. {url}',
}


def site_url(path):
    return seo.SITE_URL.rstrip('/') + path


def daily_text(user, today):
    """Текст о вызове дня или None, если сегодня уже играл."""
    st = daily_mod.streak_for(user, today=today)
    if st['played_today']:
        return None
    url = site_url(reverse('game:daily'))
    if st['current']:
        return TEXTS['daily'].format(streak=st['current'], url=url)
    return TEXTS['daily_no_streak'].format(url=url)


def event_texts(user, today):
    """Тексты о событиях «Моих олимпиад» ровно через 7 и через 1 день."""
    days = {today + timedelta(days=d): d for d in AHEAD_DAYS}
    followed = OlympiadFollow.objects.filter(user=user).values_list('olympiad_id', flat=True)
    events = (OlympiadEvent.objects
              .filter(olympiad_id__in=list(followed), olympiad__is_published=True,
                      date_status=OlympiadEvent.DateStatus.CONFIRMED,
                      date_start__in=list(days))
              .select_related('olympiad').order_by('date_start'))
    out = []
    for e in events:
        d = days[e.date_start]
        when = 'Завтра' if d == 1 else 'Через неделю'
        url = site_url(reverse('olympiads:detail', args=[e.olympiad.slug]))
        out.append(TEXTS['event'].format(when=when, olympiad=e.olympiad,
                                         kind=e.get_kind_display().lower(), url=url))
    return out
