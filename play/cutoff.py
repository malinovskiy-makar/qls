# -*- coding: utf-8 -*-
"""«Угадай проходной» и «Оцени шансы»: данные и подсчёт.

Конкурсов мало, поэтому они заданы здесь кодом, а не строками в базе:
даты, прошлые значения и итог лежат рядом с проверкой, и правка итога —
это коммит с источником, а не тихая запись в админке.

Прошлые проходные — из приказов ДОНМ (vos.olimpiada.ru/<год>/region/pre),
сверены в срезе `olympiads-forecast/moscow-reg-2027/data.csv`.
"""
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from django.utils import timezone

MSK = ZoneInfo('Europe/Moscow')

# Проходной муниципальный → региональный этап ВсОШ по экономике, Москва.
# Ключ — год регионального этапа, значение — {класс: балл из 100}.
MOSCOW_MUN_TO_REG = {
    2022: {9: 76, 10: 70, 11: 70},
    2023: {9: 65, 10: 55, 11: 55},
    2024: {9: 55, 10: 70, 11: 70},
    2025: {9: 59, 10: 63, 11: 67},
    2026: {9: 46, 10: 74, 11: 69},
}
MOSCOW_SOURCE = 'Приказы ДОНМ, vos.olimpiada.ru/<год>/region/pre'


@dataclass(frozen=True)
class Contest:
    code: str
    title: str
    subtitle: str
    grades: tuple
    max_value: int
    deadline: datetime
    past: dict
    source: str
    # Наш прогноз показываем только ПОСЛЕ своего ответа — иначе люди
    # просто перепишут его, и конкурс потеряет смысл.
    our_forecast: dict = field(default_factory=dict)
    # Итог вписывается коммитом после приказа ДОНМ, с источником.
    actual: dict = field(default_factory=dict)
    actual_source: str = ''


CONTESTS = {
    'moscow-reg-2027': Contest(
        code='moscow-reg-2027',
        title='Проходной на регион, Москва, 2027',
        subtitle='Всероссийская олимпиада по экономике: муниципальный этап → региональный',
        grades=(9, 10, 11),
        max_value=100,
        deadline=datetime(2026, 12, 24, 23, 59, tzinfo=MSK),
        past=MOSCOW_MUN_TO_REG,
        source=MOSCOW_SOURCE,
        our_forecast={9: 55, 10: 65, 11: 65},
    ),
}
CURRENT = 'moscow-reg-2027'


def is_open(contest, now=None):
    """Принимаем прогнозы до дедлайна и пока нет итога."""
    now = now or timezone.now()
    return not contest.actual and now <= contest.deadline


def past_rows(contest):
    """Строки «класс → значения по годам» для таблицы прошлых лет."""
    years = sorted(contest.past)
    rows = [{'grade': g, 'values': [contest.past[y].get(g) for y in years]}
            for g in contest.grades]
    return years, rows


def leaderboard(contest, grade, limit=20):
    """Таблица после итога: меньше промах — выше; при равенстве раньше —
    выше (кто угадал первым, рисковал больше)."""
    from problems.models import CutoffGuess

    actual = contest.actual.get(grade)
    if actual is None:
        return []
    guesses = CutoffGuess.objects.filter(
        contest=contest.code, grade=grade).select_related('user')
    ranked = sorted(guesses, key=lambda g: (abs(g.value - actual), g.updated_at))
    return [{'user': g.user, 'value': g.value, 'miss': abs(g.value - actual)}
            for g in ranked[:limit]]


def chances(score, grade, table=None):
    """«Оцени шансы»: в скольких прошлых годах этот балл прошёл бы.

    Вероятность не считаем: пять точек — не распределение, и число вроде
    «73 %» выдавало бы догадку за знание. Показываем факты по годам.
    """
    table = table or MOSCOW_MUN_TO_REG
    years = []
    for year in sorted(table):
        cutoff = table[year].get(grade)
        if cutoff is None:
            continue
        years.append({'year': year, 'cutoff': cutoff, 'passed': score >= cutoff,
                      'gap': score - cutoff})
    return {'years': years, 'passed': sum(1 for y in years if y['passed']),
            'total': len(years)}
