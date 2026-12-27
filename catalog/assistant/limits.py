"""Максимум при ограничениях-неравенствах и перебор целых наборов (27.12.2026).

Олимпиадные задачи на бюджет найма, рассадку, мощность модель перебирала словами: 6 000 токенов и три минуты на одну.
Сервер перебирает десятки тысяч наборов за доли секунды и отдаёт все лучшие сразу.
"""
import itertools
import math
import re
from fractions import Fraction

from . import algebra
from .calc import CalcError, fmt

MOST = 60000        # наборов за вызов: около секунды
SHOWN = 6
_SIGN = re.compile(r'<=|>=|≤|≥|⩽|⩾|\\leq?\b|\\geq?\b|<|>')
_SIDE = {'<=': (1, 0), '≤': (1, 0), '⩽': (1, 0), '\\le': (1, 0), '\\leq': (1, 0), '<': (1, 1),
         '>=': (-1, 0), '≥': (-1, 0), '⩾': (-1, 0), '\\ge': (-1, 0), '\\geq': (-1, 0), '>': (-1, 1)}


def split(rows):
    """→ (равенства, [(дерево g, строгое ли)]): каждое ограничение приведено к g ≥ 0. «0 <= q <= 12» это два."""
    equal, limits = [], []
    for row in rows:
        signs, sides = _SIGN.findall(row), _SIGN.split(row)
        if not signs:
            equal.append(row)
            continue
        if '=' in ''.join(sides):
            raise CalcError('В «%s» и равенство, и неравенство: раздели на две строки.' % row[:60])
        for sign, left, right in zip(signs, sides, sides[1:]):
            way, strict = _SIDE[sign]
            a, b = algebra.parse(left), algebra.parse(right)
            limits.append((('sub', b, a) if way > 0 else ('sub', a, b), bool(strict)))
    return equal, limits


def _compiled(node):
    """Дерево → функция от набора значений: перебор в десятки раз быстрее, чем `algebra.number` на каждом шаге."""
    kind = node[0]
    if kind == 'num':
        value = float(node[1])
        return lambda env: value
    if kind == 'id':
        name = node[1]
        return lambda env: env[name]
    if kind == 'fn' and node[1] in ('min', 'max'):
        parts, pick = [_compiled(x) for x in node[2]], {'min': min, 'max': max}[node[1]]
        return lambda env: pick([p(env) for p in parts])
    if kind in ('add', 'sub', 'mul', 'div'):
        a, b = _compiled(node[1]), _compiled(node[2])
        return {'add': lambda env: a(env) + b(env), 'sub': lambda env: a(env) - b(env),
                'mul': lambda env: a(env) * b(env), 'div': lambda env: a(env) / b(env)}[kind]
    if kind == 'neg':
        a = _compiled(node[1])
        return lambda env: -a(env)
    return lambda env: algebra.number(node, env)


def _fits(limits, equals, env):
    try:
        return all(g(env) > 1e-9 if strict else g(env) >= -1e-9 for g, strict in limits) and all(abs(e(env)) < 1e-9 for e in equals)
    except (CalcError, ZeroDivisionError, OverflowError, ValueError):
        return False


def whole(goal, variables, defs, rest, limits, low, high, least=False):
    """Лучшие целые наборы. → {'best': [{имя: число}], 'value', 'sets': сколько наборов подошло}."""
    free = {n: d for n, d in defs.items() if n not in variables}
    target = algebra.unfold(goal, free)
    pairs = [('sub', algebra.unfold(a, free), algebra.unfold(b, free)) for a, b in rest]
    pairs += [('sub', ('id', n), algebra.unfold(defs[n], free)) for n in variables if n in defs]
    bounds = [(algebra.unfold(g, free), strict) for g, strict in limits]
    unknown = set().union(algebra.names(target), *[algebra.names(p) for p in pairs], *[algebra.names(g) for g, _ in bounds]) - set(variables)
    if unknown:
        raise CalcError('Для перебора нужны числа: неизвестно %s.' % ', '.join(sorted(unknown)[:4]))
    f, same, inside = _compiled(target), [_compiled(p) for p in pairs], [(_compiled(g), strict) for g, strict in bounds]
    ranges, lows = [], _lows(variables, bounds, low)
    for name in variables:
        top = high if high is not None else _top(name, lows, inside)
        if top is None:
            raise CalcError('До какого числа перебирать %s? Дай to или ограничение «… <= …».' % name)
        ranges.append(range(lows[name], top + 1))
    if math.prod(len(r) for r in ranges) > MOST:
        raise CalcError('Слишком много наборов: сузь край to или вырази одну букву через другие.')
    best, found, fit = None, [], 0
    for values in itertools.product(*ranges):
        env = dict(zip(variables, map(float, values)))
        if not _fits(inside, same, env):
            continue
        try:
            y = f(env)
        except (CalcError, ZeroDivisionError, OverflowError, ValueError):
            continue
        fit += 1
        gain = -y if least else y
        if best is None or gain > best + 1e-9:
            best, found = gain, [values]
        elif abs(gain - best) <= 1e-9:
            found.append(values)
    if any(not r for r in ranges) or not found:
        return {'best': [], 'meaning': 'ни один набор целых чисел не подходит под условия'}
    out = {'best': [dict(zip(variables, map(str, v))) for v in found[:SHOWN]], 'value': fmt(algebra._tidy(-best if least else best)),
           'sets': fit, 'searched': {n: '%d…%d' % (r[0], r[-1]) for n, r in zip(variables, ranges)}}
    if len(found) > SHOWN:
        out['note'] = 'Лучших наборов %d, показаны первые %d.' % (len(found), SHOWN)
    return out


def _top(name, lows, inside, most=200):
    """Верхний край буквы, если остальные стоят на нижнем: дальше ограничение уже не пускает. Не нашли край: None."""
    env, entered = {n: float(x) for n, x in lows.items()}, False
    for x in range(lows[name], most + 1):
        fit = _fits(inside, [], dict(env, **{name: float(x)}))
        if entered and not fit:
            return x
        entered = entered or fit
    return None


def _lows(variables, bounds, low):
    """Нижний край каждой буквы по ограничениям на неё одну: «x >= 1»."""
    out = {}
    for name in variables:
        own = [(g, strict) for g, strict in bounds if algebra.names(g) == {name}]
        start, _, _ = edges(name, own, {}, None, None, True)
        out[name] = max(low, math.ceil(start)) if start is not None else low
    return out


PLANTS = 60


def mixed(text, count, var, defs, low, high, least=False):
    """Число заводов целое, выпуск любой: лучшее `count` от 1 до 60 и точный максимум по `var` при нём."""
    free = {n: d for n, d in defs.items() if n not in (count, var)}
    target = algebra.unfold(algebra.parse(text), free)
    if algebra.names(target) - {count, var}:
        raise CalcError('Для перебора нужны числа: неизвестно %s.' % ', '.join(sorted(algebra.names(target) - {count, var})[:4]))
    if high is None:
        raise CalcError('Задай верхний край %s (to).' % var)
    f, a, b, sign = _compiled(target), float(low or 0), float(high), -1 if least else 1
    rows = []
    for n in range(1, PLANTS + 1):
        def g(x, n=float(n)):
            try:
                return sign * f({count: n, var: x})
            except (CalcError, ZeroDivisionError, OverflowError, ValueError):
                return -math.inf
        xs = [a + (b - a) * i / 200 for i in range(201)]
        ys = [g(x) for x in xs]
        k = max(range(201), key=ys.__getitem__)
        rows.append((g(algebra._golden(g, xs[max(0, k - 1)], xs[min(200, k + 1)])), n))
    best = max(y for y, _ in rows)
    if best == -math.inf:
        raise CalcError('На этом отрезке выражение не определено.')
    out = []
    for n in [n for y, n in rows if y >= best - 1e-6 * max(1.0, abs(best))][:SHOWN]:
        got = algebra.extremum(text, var, dict(free, **{count: ('num', Fraction(n))}), low, high, False, least)
        out.append({count: str(n), var: [algebra.show(x) for x in got['at']] if len(got['at']) > 1 else algebra.show(got['at'][0]),
                    'value': algebra.show(got['value'])})
    near = {str(n): fmt(algebra._tidy(sign * y, 20, 1e-7)) for y, n in rows if abs(n - int(out[0][count])) == 1 and y > -math.inf}
    return {'best': out, 'next_to_it': near, 'searched': {count: '1…%d' % PLANTS},
            **({'note': 'Лучшее значение на краю перебора: дальше может быть больше.'} if rows[-1][0] >= best - 1e-9 else {})}


def edges(var, limits, defs, a, b, integer=False):
    """Простые ограничения одной буквы («Q <= 12») сужают отрезок. → (край, край, сложные ограничения).
    `integer`: перебор целых, и «Q < 25» это 24; у любого Q край открыт, но максимум ищем до него."""
    hard = []
    for g, strict in limits:
        try:
            top, down = algebra.exact(algebra.unfold(g, {n: d for n, d in defs.items() if n != var}))
            poly = algebra._by(top, var)
            if algebra._number(down) is None or not poly or max(poly) != 1 or algebra._number(poly[1]) is None or algebra._number(poly.get(0, {})) is None:
                raise algebra.NotExact('')
        except algebra.NotExact:
            hard.append((g, strict))
            continue
        slope, free = algebra._number(poly[1]) / algebra._number(down), algebra._number(poly.get(0, {})) / algebra._number(down)
        point = -free / slope
        if integer:
            nearest = math.ceil(point) if slope > 0 else math.floor(point)
            point = Fraction(nearest + ((1 if slope > 0 else -1) if strict and nearest == point else 0))
        if slope > 0:
            a = point if a is None else max(a, point)
        else:
            b = point if b is None else min(b, point)
    return a, b, hard


def allowed(sol, limits):
    """Проходит ли решение системы неравенства. Чего не проверить (буквы, лишние имена), то не отсеиваем."""
    env = {n: float(x) for n, x in sol.items() if not isinstance(x, tuple)}
    return all(_fits([(_compiled(g), strict)], [], env) for g, strict in limits if algebra.names(g) <= set(env))
