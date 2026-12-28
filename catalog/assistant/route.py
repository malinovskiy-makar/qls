"""Какая модель ведёт ход (28.12.2026).

По умолчанию одна на всё: `ASSISTANT_PROVIDER` и `ASSISTANT_AGENT_MODEL`, их и меняют, чтобы сменить основную модель.
`ASSISTANT_ROUTES` отдаёт простые ходы другой модели: JSON «намерение → поставщик:модель», например
`{"lore": "deepseek:deepseek-flash", "plan": "deepseek:deepseek-flash"}`. Простой ход: задачи на экране нет, страниц
нет, формул и счёта в реплике нет. Проверка, решение и всё, что у задачи, остаются на основной модели.
Модель без цены в `AI_PRICES` не берём: расход не посчитать.
"""
import re

from django.conf import settings

from catalog.assistant import policy

_MATH = re.compile(r'=|\d\s*[-+*/^]\s*[\dA-Za-zА-Яа-я(]|\b(?:MR|MC|TC|TR|AC)\b')


def choose(text, explicit='', problem=None, pages=()):
    """(поставщик, модель) для реплики."""
    main = (getattr(settings, 'ASSISTANT_PROVIDER', '') or 'glm', getattr(settings, 'ASSISTANT_AGENT_MODEL', '') or '')
    routes = getattr(settings, 'ASSISTANT_ROUTES', None) or {}
    if not routes or problem is not None or pages or _MATH.search(text or ''):
        return main
    target = str(routes.get(policy.intent_of(text, explicit)) or '')
    name, _, model = target.partition(':')
    if not name or model not in getattr(settings, 'AI_PRICES', {}):
        return main
    return name, model
