# -*- coding: utf-8 -*-
"""Данные мини-аппа `/play/` (ветка мини-аппа, 18.12.2026).

Модели живут в `problems` по правилу проекта (CLAUDE.md, «Модели живут
только в problems»), хотя экраны — в приложении `play`.

⚠️ Ни одна модель не хранит данных из Telegram: вход через Telegram
запрещён (ст. 13.55 КоАП), а для напоминаний используется уже существующая
привязка `vp.VPTelegramLink` (привязка — не вход, docs/VP.md).
"""
from django.conf import settings
from django.db import models


class CutoffGuess(models.Model):
    """«Угадай проходной»: прогноз человека на проходной балл.

    Конкурс задаётся кодом в `play/cutoff.py` (CONTESTS), а не строкой в
    базе: их мало, и правила с датами должны лежать рядом с кодом проверки.
    Один прогноз на человека, конкурс и класс; до дедлайна его можно менять.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='cutoff_guesses', verbose_name='Пользователь')
    contest = models.CharField('Конкурс', max_length=40)
    grade = models.PositiveSmallIntegerField('Класс')
    value = models.PositiveSmallIntegerField('Прогноз')
    created_at = models.DateTimeField('Создан', auto_now_add=True)
    updated_at = models.DateTimeField('Изменён', auto_now=True)

    class Meta:
        verbose_name = 'Прогноз проходного'
        verbose_name_plural = 'Прогнозы проходного'
        constraints = [models.UniqueConstraint(
            fields=['user', 'contest', 'grade'], name='play_cutoff_guess_uniq')]

    def __str__(self):
        return '{} · {} · {} кл. · {}'.format(self.user, self.contest, self.grade, self.value)


class FoodcourtResult(models.Model):
    """Сыгранный фестиваль «Фудкорта».

    Решения игрока хранятся целиком: по ним сервер пересчитывает прибыль
    сам (клиенту не верим), а друг по коду играет против этой же стратегии.
    Гость тоже получает запись (user пустой) — иначе он не смог бы вызвать
    друга; в таблицы гостевые записи не попадают.
    """
    code = models.CharField('Код', max_length=12, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             null=True, blank=True, related_name='foodcourt_results',
                             verbose_name='Пользователь')
    seed = models.PositiveIntegerField('Фестиваль')
    against = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='challengers', verbose_name='Вызов от')
    decisions = models.JSONField('Решения по раундам', default=list)
    total = models.IntegerField('Прибыль')
    engine_version = models.PositiveSmallIntegerField('Версия правил', default=1)
    created_at = models.DateTimeField('Сыгран', auto_now_add=True)

    class Meta:
        verbose_name = 'Фудкорт: фестиваль'
        verbose_name_plural = 'Фудкорт: фестивали'
        indexes = [models.Index(fields=['seed', '-total'], name='play_fc_seed_total')]

    def __str__(self):
        return '{} · фестиваль {} · {}'.format(self.user or 'гость', self.seed, self.total)


class PlayReminder(models.Model):
    """Согласие на напоминания от бота: что именно присылать.

    Включает сам человек на `/play/reminders/`; без привязанного Telegram
    сообщения не уходят (адрес берётся из `vp.VPTelegramLink`).
    """
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='play_reminder', verbose_name='Пользователь')
    daily = models.BooleanField('Вызов дня', default=False)
    olympiads = models.BooleanField('Туры моих олимпиад', default=False)
    last_daily_sent = models.DateField('Последнее о вызове дня', null=True, blank=True)
    updated_at = models.DateTimeField('Изменено', auto_now=True)

    class Meta:
        verbose_name = 'Напоминания мини-аппа'
        verbose_name_plural = 'Напоминания мини-аппа'

    def __str__(self):
        return '{}: вызов {} · олимпиады {}'.format(self.user, self.daily, self.olympiads)
