# -*- coding: utf-8 -*-
"""Разослать напоминания мини-аппа: вызов дня и туры «Моих олимпиад».

Запускать раз в день по таймеру (например, 17:00 МСК). Без `--send` только
печатает, кому и что ушло бы. Повтор в тот же день вызов дня не шлёт
(`PlayReminder.last_daily_sent`); о событиях пишет только за 7 и за 1 день,
поэтому второй запуск за день продублирует лишь их — не запускать дважды.
"""
from django.core.management.base import BaseCommand

from game import daily as daily_mod
from play import reminders as rm
from problems.models import PlayReminder
from vp import telegram
from vp.models import VPTelegramLink


class Command(BaseCommand):
    help = 'Напоминания мини-аппа в Telegram (по умолчанию — сухой прогон).'

    def add_arguments(self, parser):
        parser.add_argument('--send', action='store_true', help='Отправить по-настоящему.')

    def handle(self, *args, send=False, **opts):
        today = daily_mod.today()
        links = dict(VPTelegramLink.objects.values_list('user_id', 'tg_user_id'))
        prefs = (PlayReminder.objects.filter(user_id__in=list(links))
                 .exclude(daily=False, olympiads=False).select_related('user'))
        if send and not telegram.enabled():
            self.stderr.write('Telegram не настроен — ничего не отправлено.')
            return
        sent = failed = 0
        for pref in prefs:
            texts = []
            daily_due = pref.daily and pref.last_daily_sent != today
            if daily_due:
                t = rm.daily_text(pref.user, today)
                if t:
                    texts.append(t)
            if pref.olympiads:
                texts.extend(rm.event_texts(pref.user, today))
            if not texts:
                continue
            if not send:
                self.stdout.write('%s: %d сообщ.' % (pref.user_id, len(texts)))
                continue
            try:
                telegram.call('sendMessage', chat_id=links[pref.user_id],
                              text='\n\n'.join(texts), disable_web_page_preview=True)
            except telegram.TelegramError as error:
                failed += 1
                self.stderr.write('%s: %s' % (pref.user_id, error.kind))
                continue
            sent += 1
            if daily_due:
                pref.last_daily_sent = today
                pref.save(update_fields=['last_daily_sent'])
        self.stdout.write('Отправлено: %d, ошибок: %d%s' % (sent, failed, '' if send else ' (сухой прогон)'))
