"""Запись, в которой модель зовёт счёт, приводим к той, что понимает algebra (27.12.2026).

Замер: 11 вызовов calculate из 24 получили отказ, хотя смысл был ясен («Q1 + Q2 when P=25», «π1, π2», пустая цель у max,
«MRC = …»). Каждый отказ это лишний круг модели. Здесь меняется только запись; неоднозначное не угадываем, отказ остаётся.
"""
import re

from . import algebra
from .calc import CalcError

#: Греческие буквы и Q*: имена, которых нет в разборе. Наружу возвращаем как было.
_GREEK = {'λ': 'x_lambda', 'μ': 'x_mu', 'ε': 'x_eps', 'η': 'x_eta', 'α': 'x_alpha', 'β': 'x_beta', 'δ': 'x_delta', 'θ': 'x_theta',
          'τ': 'x_tau', 'ρ': 'x_rho', 'σ': 'x_sigma', 'φ': 'x_phi', 'ω': 'x_omega'}
_PI = re.compile(r'π\s?_?(\d)?(?![A-Za-z])')
_STAR = re.compile(r'\b([A-Za-z]{1,3}\d?)\*(?=\s*(?:=|$|[,;)/+])|\s+\*)')
#: «MRC = …»: слитные заглавные слева от равенства это одна величина, а не M·R·C.
_CAPS = re.compile(r'^\s*([A-Z]{3,6})(\d?)\s*(?:\([A-Za-z]\d?\)\s*)?=')
_WHEN = re.compile(r'\s*(?:,?\s*\b(?:when|if|for|at|where)\b|,?\s*(?<![а-яё])(?:при|если|где)(?![а-яё])|\|)\s*(?=[A-Za-z]\w*\s*=)', re.I)
#: Что ищут, когда цель у max не названа.
_GOAL = re.compile(r'(?:profit|pi|prib|U|TU|TR|W|SW)\d?', re.I)


def tidy(args):
    """→ (аргументы calculate в понятной записи, {имя для счёта: имя модели})."""
    a, back = dict(args), {}
    given = [str(x) for x in a.get('given') or [] if str(x).strip()]
    text = str(a.get('expression') or '').strip()
    parts = _WHEN.split(text)
    if len(parts) > 1 and parts[0]:
        # «Q1 + Q2 when P=25, t=2»: условия точки идут к given
        text, given = parts[0], given + [x for p in parts[1:] for x in re.split(r'[;,]\s+|\s+(?:and|и)\s+', p) if '=' in x]
    caps = {m.group(1) for x in given + text.split(';') if (m := _CAPS.match(x)) and m.group(1) not in algebra._NAMES}

    def clean(row):
        row = _PI.sub(lambda m: 'pi' + (m.group(1) or ''), str(row).replace('**', '^'))
        for sign, name in _GREEK.items():
            if sign in row:
                row, back[name] = re.sub(r'\s*%s(?=[A-Za-z])' % sign, ' %s*' % name, row).replace(sign, name), sign
        for name in caps:
            new = name[0] + '_' + name[1:]
            row, back[new] = re.sub(r'(?<![A-Za-z_])%s(?![A-Za-z_])' % name, new, row), name
        return row

    def star(m):
        back[m.group(1) + '_opt'] = m.group(1) + '*'
        return m.group(1) + '_opt'
    given = [_chain(_STAR.sub(star, clean(x))) for x in given]
    a['given'], a['expression'] = given, _STAR.sub(star, clean(text))
    for key in ('unknowns',):
        if a.get(key):
            a[key] = [_STAR.sub(star, clean(x)) for x in a[key]]
    if a.get('variable'):
        a['variable'] = clean(a['variable'])
    if a.get('find') in ('max', 'min') and not a['expression']:
        a['expression'] = _goal(given)
    return a, back


def _chain(row):
    """«MRC = w + w'L = 10 + 2L»: непонятное звено цепочки пропускаем, если остальные читаются."""
    sides = row.split('=')
    if len(sides) < 3:
        return row
    good = []
    for side in sides:
        try:
            algebra.parse(side)
            good.append(side)
        except CalcError:
            continue
    return '='.join(good) if len(good) > 1 and good[0] is sides[0] else row


def _goal(given):
    names = [m.group(1) for x in given if (m := re.match(r'\s*([A-Za-z]\w*)\s*=', x))]
    goals = [n for n in names if _GOAL.fullmatch(n)]
    first = [n for n in goals if re.match(r'(?:profit|pi|prib)', n, re.I)] or goals
    return first[0] if len(first) == 1 else names[0] if len(names) == 1 else ''


def restore(value, back):
    """Имена в ответе: те, что писала модель."""
    if not back:
        return value
    if isinstance(value, dict):
        return {restore(k, back): restore(v, back) for k, v in value.items()}
    if isinstance(value, list):
        return [restore(v, back) for v in value]
    if isinstance(value, str):
        for name, own in back.items():
            value = re.sub(r'(?<![A-Za-z_])%s(?![A-Za-z_])' % name, lambda m, own=own: own, value)
    return value


def pieces(text):
    """«π1, π2; P*Q» → отдельные выражения. Скобки не режем: min(a; b) это одно."""
    out, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += (c == '(') - (c == ')')
        if not depth and (c == ';' or c == ',' and not re.match(r',\d', text[i:]) and text[i + 1:i + 2].strip() == ''):
            out.append(text[start:i])
            start = i + 1
    out.append(text[start:])
    return [x.strip() for x in out if x.strip()]
