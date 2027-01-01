"""Какая модель ведёт ход (28.12.2026).

По умолчанию одна на всё: `ASSISTANT_PROVIDER` и `ASSISTANT_AGENT_MODEL`, их и меняют, чтобы сменить основную модель.
`ASSISTANT_ROUTES` отдаёт простые ходы другой модели: JSON «намерение → поставщик:модель», например
`{"lore": "deepseek:deepseek-flash", "plan": "deepseek:deepseek-flash"}`. Простой ход: задачи на экране нет, страниц
нет, формул и счёта в реплике нет. Проверка, решение и всё, что у задачи, остаются на основной модели.
`ASSISTANT_CHECK_MODEL` («поставщик:модель») забирает ходы с листами ученика: на 60 настоящих работах Sonnet 5.6 разошёлся с
жюри на 10 % максимума, glm-5.4 на 13,8 % (28.12.2026). Решает условие по-прежнему `ASSISTANT_SOLVE_MODEL`.
Модель без цены в `AI_PRICES` не берём: расход не посчитать.
"""
import re

from django.conf import settings

from catalog.assistant import policy

_MATH = re.compile(r'=|\d\s*[-+*/^]\s*[\dA-Za-zА-Яа-я(]|\b(?:MR|MC|TC|TR|AC)\b')


def choose(text, explicit='', problem=None, pages=()):
    """(поставщик, модель) для реплики."""
    main = (getattr(settings, 'ASSISTANT_PROVIDER', '') or 'glm', getattr(settings, 'ASSISTANT_AGENT_MODEL', '') or '')
    if pages:
        return _named(getattr(settings, 'ASSISTANT_CHECK_MODEL', '')) or main
    routes = getattr(settings, 'ASSISTANT_ROUTES', None) or {}
    if not routes or problem is not None or _MATH.search(text or ''):
        return main
    return _named(routes.get(policy.intent_of(text, explicit))) or main


def _named(target):
    name, _, model = str(target or '').partition(':')
    return (name, model) if name and model in getattr(settings, 'AI_PRICES', {}) else None
