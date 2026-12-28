"""Ссылка на готовый график: вход «Графиков» `#f=1j<base64url(JSON)>` (таблица имён в calc2/CLAUDE.md, 28.12.2026).

Адрес собирает сервер: модель называет только модель графика и формулы, их вид проверяем здесь.
"""
import base64
import json
import math
import re

from django.conf import settings
from django.urls import reverse

#: Модель графика: какие формулы она принимает и что из них обязательно.
MODELS = {'sd': (('demand', 'supply'), ('demand', 'supply')),
          'tax': (('demand', 'supply', 'tax', 'side'), ('demand', 'supply', 'tax')),
          'mono': (('demand', 'mc', 'tc'), ('demand',)),
          'costs': (('tc',), ('tc',)),
          'ppf': (('ppf',), ('ppf',))}
LABEL = {'sd': 'Спрос и предложение на графике', 'tax': 'Налог на графике', 'mono': 'Монополия на графике',
         'costs': 'Издержки на графике', 'ppf': 'КПВ на графике'}
_FORMULA = re.compile(r'[0-9A-Za-z .,+\-*/^()=√]{1,200}')
_NAMES = {'q', 'p', 'x', 'y', 'sqrt', 'ln', 'exp', 'min', 'max', 'tc', 'mc'}


class BadGraph(ValueError):
    """График по этим данным не построить: текст для модели."""


def enabled():
    return bool(getattr(settings, 'ASSISTANT_GRAPHS', False))


def _formula(name, value):
    text = str(value).strip().replace('−', '-').replace('·', '*').replace('×', '*')
    if not _FORMULA.fullmatch(text):
        raise BadGraph('%s: нужна одна формула обычной записью, например 100 - 2Q.' % name)
    if {w.lower() for w in re.findall(r'[A-Za-z]+', text)} - _NAMES:
        raise BadGraph('%s: в формуле остались буквы-параметры. Подставь числа или обойдись без графика.' % name)
    return text


def _positive(name, value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0
    if not math.isfinite(number) or number <= 0:
        raise BadGraph('%s: нужно положительное число.' % name)
    return int(number) if number.is_integer() else number


def link(a):
    """(подпись, адрес) по аргументам вызова или BadGraph."""
    model = a.get('model')
    if model not in MODELS:
        raise BadGraph('Такого графика нет: есть sd, tax, mono, costs, ppf.')
    names, needed = MODELS[model]
    given = {}
    for name in names:
        value = a.get(name)
        if value in (None, ''):
            continue
        if name == 'tax':
            given[name] = _positive(name, value)
        elif name == 'side':
            given[name] = 'buyer' if value == 'buyer' else 'seller'
        else:
            given[name] = _formula(name, value)
    missing = [n for n in needed if n not in given]
    if model == 'mono' and not {'mc', 'tc'} & set(given):
        missing.append('mc или tc')
    if missing:
        raise BadGraph('Для этого графика не хватает: %s.' % ', '.join(missing))
    data = {'v': 1, 'model': model, 'set': given}
    if a.get('q_max') and a.get('p_max'):
        data['view'] = {'Qmax': _positive('q_max', a['q_max']), 'Pmax': _positive('p_max', a['p_max'])}
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return LABEL[model], '%s#f=1j%s' % (reverse('calc2:calculator'), base64.urlsafe_b64encode(raw).decode('ascii').rstrip('='))
