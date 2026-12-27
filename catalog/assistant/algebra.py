"""Точная алгебра помощника: системы уравнений, буквы-параметры, максимум на отрезке (27.12.2026).

`calc.py` считает числа и одно уравнение с одной неизвестной. Живые замеры показали, что ошибки
помощника рождаются дальше: монополия в две строки, реакция Курно с буквами, край отрезка, издержки
как интеграл от MC. Здесь это считает сервер, без eval и без новых библиотек.

Как устроено. Запись разбирает тот же разборщик `calc`, но с функциями min, max, ln, exp и корнем.
Алгебра идёт в дробях многочленов от нескольких букв с коэффициентами Fraction, поэтому ответ точный.
Там, где точного пути нет (корни, дробные степени, изломы), считаем числом и честно помечаем «≈».

Границы: до 12 равенств, до 300 слагаемых, степень до 12, числа до 1e30, поиск на отрезке 2 000 точек.
"""
import contextlib
import contextvars
import itertools
import math
import re
import time
from fractions import Fraction

from .calc import _PLAIN, REAL_FUNCS, WORD, CalcError, _norm, _Parser, _sqrt, _tokens, _try, _wrong, fmt

MAX_EQUATIONS = 12
MAX_TERMS = 300
MAX_DEGREE = 12
MAX_NUMBER = 10 ** 30
MAX_TEXT = 300
GRID = 2000
ONE = {(): Fraction(1)}

#: Слитные записи, которые в экономике одна величина. Остальные слитные буквы читаем как произведение.
_NAMES = {'MR', 'MC', 'TR', 'TC', 'AC', 'AR', 'VC', 'FC', 'AVC', 'AFC', 'ATC', 'CS', 'PS', 'DWL', 'MP', 'MPL',
          'MPK', 'MRC', 'MRP', 'MRPL', 'MRPK', 'VMP', 'VMPL', 'MFC', 'TRC', 'APL', 'APK', 'MPC', 'MRT', 'AP', 'PV', 'FV', 'NPV', 'CF', 'NX', 'TS', 'SW', 'TFC', 'TVC', 'MU', 'TU', 'MRS', 'GDP', 'pi', 'Pi', 'PR', 'Pr', 'Ans'}


_SLOPE = re.compile(r'\\?\bd\s?([A-Z][A-Za-z]{0,2}\d?)\s*/\s*d\s?([A-Za-z]\d?)(?![A-Za-z])')
_SLOPE_LONG = re.compile(r'\bd\s*(\((?:[^()]|\([^()]*\))*\))\s*/\s*d\s?([A-Za-z]\d?)(?![A-Za-z])')


#: «TC(Q)» и «P(5)»: функция от буквы или числа, а не умножение.
_APPLIED = re.compile(r'(?<![A-Za-z\d_])([A-Za-z]{1,12}\d?|[A-Za-z]_[A-Za-z\d])(?:\(|\s(?=\(\s*\d+[.,]?\d*\s*\))\()\s*([A-Za-z](?:_[A-Za-z\d]{1,8}|\d)?|-?\d+(?:[.,]\d+)?(?:\s*[-+]\s*\d+)*)\s*\)')


def _value_of_function(m):
    name, arg = m.group(1), m.group(2)
    if name.lower() in REAL_FUNCS or name == 'sqrt':
        return m.group(0)
    if arg[0].isalpha() and len(name) > 1 and len(_letters(name)) == 1:
        return name                              # TC(Q) = … это просто TC
    raise CalcError('Запись %s неясна: умножение пиши через *, а значение функции считай через given: %s = …'
                    % (m.group(0), arg if arg[0].isalpha() else 'Q = %s' % arg))


#: Русские буквы, неотличимые от латинских: К, В, Р в рукописи и в условии.
_TWINS = str.maketrans('АВСЕКМНОРТХаеорсху', 'ABCEKMHOPTXaeopcxy')


def _named(text):
    """Имена величин так, как их пишут в решениях: P^*, Q^d, Q_{1}, \\pi, К."""
    text = re.sub(r'\\(?:mathrm|text|operatorname)\{([A-Za-z]+)\}', r'\1', text)
    text = re.sub(r'_\{([A-Za-z\d]{1,8})\}', r'_\1', text)
    if re.search(r'\b([A-Za-z]\w{0,3})\^\{?\*\}?.*\b\1\b(?!\^\{?\*)|\b([A-Za-z]\w{0,3})\b(?!\^\{?\*).*\b\2\^\{?\*', text):
        raise CalcError('Y^* и Y это разные величины: обозначь их разными буквами.')
    if re.search(r'[A-Za-z\d]\^\{?0\}?(?![\d.,])', text):
        raise CalcError('U^0 это нулевая степень или номер набора? Обозначь набор иначе.')
    text = re.sub(r'(?<=[A-Za-z\d])\^\{?\*\}?(?!\s*[\d(A-Za-z])', '', text)      # P^*: равновесная цена
    text = re.sub(r'\b([QqPp])\^\{?([dsDS])\}?(?![A-Za-z\d])', lambda m: m.group(1) + m.group(2).lower(), text)
    return re.sub(r'(?<![А-Яа-яЁё])[АВСЕКМНОРТХаеорсху](?![А-Яа-яЁё])', lambda m: m.group(0).translate(_TWINS), text)


#: «23\\frac{1}{3}»: в школьной записи это 23 и одна треть, в формуле может быть и произведением. Не гадаем.
_MIXED = re.compile(r'\d\s*\\[dt]?frac\s*\{\s*\d+\s*\}\s*\{\s*\d+\s*\}')


def _digits(text):
    """Числа как их набирают в решениях: 1{,}05 и 980 000."""
    text = text.replace('{,}', ',').replace('\u00a0', ' ').replace('\u202f', ' ')
    text = re.sub(r'(?<=\d)(?:\\[,;: ]|\{\s?\}|~|[ \t])+(?=\d{3}(?!\d))', ' ', text)
    return re.sub(r'(?<![\d.,_^])\d{1,3}(?: \d{3})+(?!\d)', lambda m: m.group(0).replace(' ', ''), text)


# ─── Разбор ──────────────────────────────────────────────────────────────

def parse(text):
    text = str(text or '')
    if len(text) > MAX_TEXT:
        raise CalcError('Слишком длинная запись: раздели её на части.')
    # Производную модель пишет по-разному: d(TR)/dQ, dTC/dQ. Обе записи это diff(…; Q).
    text = _SLOPE_LONG.sub(r'diff(\1; \2)', _SLOPE.sub(r'diff(\1; \2)', text))
    text = re.sub(r'\bπ\b|\\pi\b', 'pi', _digits(text))
    if _MIXED.search(text):
        raise CalcError('2\\frac{1}{3} это смешанное число или произведение? Напиши 2+1/3 или 2*(1/3).')
    if re.search(r'\d[ \t]+\d', text):
        raise CalcError('Между числами пробел без знака: 2,3 1,4.')
    text = _APPLIED.sub(_value_of_function, _named(text))
    # «min(20, P)»: запятая с пробелом разделяет, «2,5» остаётся десятичной дробью.
    text = re.sub(r',(?=\s)', ';', text)
    return _split(_Parser(_tokens(_norm(text), funcs=True, limit=MAX_TEXT)).parse())


def _letters(name):
    """«bQ» → b·Q, «PQ» → P·Q; «MC», «Qd», «q1», «P_a» остаются одним именем."""
    if name in _NAMES or len(name) == 1 or re.fullmatch(r'([A-Z])\1+\d?', name) or '_' in name or WORD.fullmatch(name) or re.fullmatch(r'[A-Za-z]\d+', name):
        return [name]
    if name.rstrip('0123456789') in _NAMES or re.fullmatch(r'[A-Z][a-z]\d?|[pq][a-or-z]', name):
        return [name]
    return re.findall(r'[A-Za-z]\d*', name)


def _split(node):
    if node[0] == 'id':
        parts = [('id', n) for n in _letters(node[1])]
        out = parts[0]
        for p in parts[1:]:
            out = ('mul', out, p)
        return out
    return tuple(_split(x) if isinstance(x, tuple) else [_split(y) for y in x] if isinstance(x, list) else x for x in node)


def names(node):
    if node[0] == 'id':
        return {node[1]}
    out = set()
    for x in node[1:]:
        for y in x if isinstance(x, list) else [x]:
            if isinstance(y, tuple):
                out |= names(y)
    return out


def _divisors(node):
    """Всё, на что в записи делят: после сокращения дроби об этом уже не узнать."""
    out = [node[2]] if node[0] == 'div' else []
    for x in node[1:]:
        for y in x if isinstance(x, list) else [x]:
            if isinstance(y, tuple):
                out += _divisors(y)
    return out


def replace(node, defs):
    if node[0] == 'id':
        return defs.get(node[1], node)
    return tuple(replace(x, defs) if isinstance(x, tuple) else [replace(y, defs) for y in x] if isinstance(x, list) else x
                 for x in node)


# ─── Многочлены: {((имя, степень), …): Fraction} ─────────────────────────

def _clean(p):
    p = {m: c for m, c in p.items() if c}
    if len(p) > MAX_TERMS:
        raise CalcError('Слишком много слагаемых.')
    for m, c in p.items():
        if sum(k for _, k in m) > MAX_DEGREE:
            raise CalcError('Слишком высокая степень.')
        if abs(c.numerator) > MAX_NUMBER or c.denominator > MAX_NUMBER:
            raise CalcError('Число вне границ.')
    return p


def _add(a, b, sign=1):
    out = dict(a)
    for m, c in b.items():
        out[m] = out.get(m, 0) + sign * c
    return _clean(out)


#: Когда пора бросить счёт (время по часам процесса): редкие системы с корнями и буквами считались бы секундами.
_UNTIL = contextvars.ContextVar('algebra_until', default=None)


@contextlib.contextmanager
def budget(seconds):
    """Внутри блока точный счёт длится не дольше `seconds`: дальше CalcError, как у непонятной записи."""
    token = _UNTIL.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _UNTIL.reset(token)


def _mul(a, b):
    until = _UNTIL.get()
    if until is not None and time.monotonic() > until:
        raise CalcError('Счёт слишком долгий: раздели задачу на части.')
    if len(a) * len(b) > MAX_TERMS * 20:
        raise CalcError('Слишком много слагаемых.')
    out = {}
    for ma, ca in a.items():
        for mb, cb in b.items():
            powers = dict(ma)
            for n, k in mb:
                powers[n] = powers.get(n, 0) + k
            m = tuple(sorted(powers.items()))
            out[m] = out.get(m, 0) + ca * cb
    return _clean(out)


def _vars(p):
    return {n for m in p for n, _ in m}


def _by(p, var):
    """Коэффициенты многочлена при степенях `var`: {степень: многочлен от остальных}."""
    out = {}
    for m, c in p.items():
        k = dict(m).get(var, 0)
        out.setdefault(k, {})[tuple(x for x in m if x[0] != var)] = c
    return out


def _number(p):
    """Значение многочлена без букв или None."""
    return p.get((), Fraction(0)) if not _vars(p) else None


def _content(p):
    """Общий числовой множитель, знак по старшему слагаемому."""
    if not p:
        return Fraction(1)
    num = math.gcd(*[abs(c.numerator) for c in p.values()])
    den = math.lcm(*[c.denominator for c in p.values()])
    lead = p[max(p, key=lambda m: (sum(k for _, k in m), m))]
    return Fraction(num, den) * (1 if lead > 0 else -1)


def _scale(p, q):
    return {m: c * q for m, c in p.items()}


def _divide(a, b):
    """a / b нацело или None."""
    if not a:
        return {}
    n = _number(b)
    if n is not None:
        return _scale(a, 1 / n) if n else None
    var = min(_vars(b))
    bs, rest, out = _by(b, var), dict(a), {}
    top = max(bs)
    while rest:
        rs = _by(rest, var)
        k = max(rs)
        if k < top:
            return None
        q = _divide(rs[k], bs[top])
        if q is None:
            return None
        piece = _mul(q, {((var, k - top),) if k > top else (): Fraction(1)})
        out = _add(out, piece)
        rest = _add(rest, _mul(piece, b), -1)
    return out


def _gcd(a, b):
    """Общий множитель двух многочленов: обычный алгоритм Евклида по одной букве, вглубь по остальным."""
    if not a:
        return b
    if not b:
        return a
    shared = _vars(a) & _vars(b)
    if not shared:
        return ONE
    var = min(shared)

    def primitive(p):
        common = {}
        for c in _by(p, var).values():
            common = _gcd(common, c)
        return common, _divide(p, common)
    (ca, a), (cb, b) = primitive(a), primitive(b)
    while b:
        bs = _by(b, var)
        top = max(bs)
        if top == 0:
            a = ONE
            break
        rest = a
        while rest and max(_by(rest, var)) >= top:      # псевдоостаток: без дробей от букв
            rs = _by(rest, var)
            k = max(rs)
            shift = {((var, k - top),) if k > top else (): Fraction(1)}
            rest = _add(_mul(rest, bs[top]), _mul(_mul(rs[k], shift), b), -1)
        a, b = b, primitive(rest)[1] if rest else {}
        if b:
            b = _scale(b, 1 / _content(b))
    return _mul(_gcd(ca, cb), a)


# ─── Дроби многочленов: (числитель, знаменатель) ─────────────────────────

def _ratio(num, den):
    if not den:
        raise CalcError('Деление на ноль.')
    if not num:
        return {}, ONE
    try:
        common = _gcd(num, den)
        num, den = _divide(num, common), _divide(den, common)
    except CalcError:
        pass                      # не сократилось: дробь всё равно верная
    k = _content(den)
    return _scale(num, 1 / k), _scale(den, 1 / k)


def _plus(a, b, sign=1):
    if a[1] == b[1]:
        return _ratio(_add(a[0], b[0], sign), a[1])
    return _ratio(_add(_mul(a[0], b[1]), _mul(b[0], a[1]), sign), _mul(a[1], b[1]))


def _times(a, b):
    return _ratio(_mul(a[0], b[0]), _mul(a[1], b[1]))


def _over(node):
    """По какой букве производная."""
    if len(node[2]) != 2 or node[2][1][0] != 'id':
        raise CalcError('Производную пиши как d(TC)/dQ.')
    return node[2][1][1]


class NotExact(CalcError):
    """Запись верная, но точной дробью не считается: корень, ln, min, дробная степень."""


def exact(node):
    """Дерево → дробь многочленов."""
    kind = node[0]
    if kind == 'num':
        return ({(): node[1]} if node[1] else {}), ONE
    if kind == 'id':
        return {((node[1], 1),): Fraction(1)}, ONE
    if kind == 'neg':
        a = exact(node[1])
        return _scale(a[0], -1), a[1]
    if kind == 'root':
        a = exact(node[1])
        value = value_of(a)
        root = _sqrt(value) if value is not None and value >= 0 else None
        if root is None:
            raise NotExact('Точного корня нет.')
        return ({(): root} if root else {}), ONE
    if kind == 'fn' and node[1] == 'diff':
        return derivative(exact(node[2][0]), _over(node))
    if kind == 'fn':
        values = [value_of(exact(x)) for x in node[2]]
        if node[1] in ('min', 'max') and None not in values:
            v = (min if node[1] == 'min' else max)(values)
            return ({(): v} if v else {}), ONE
        if node[1] == 'abs' and None not in values:
            return ({(): abs(values[0])} if values[0] else {}), ONE
        raise NotExact('Функция %s точной дробью не считается.' % node[1])
    a = exact(node[1])
    if kind == 'pow':
        n = value_of(exact(node[2]))
        if n is None:
            raise NotExact('Степень с буквой точно не считаю.')
        if n.denominator == 2 and value_of(a) is not None and value_of(a) >= 0 and _sqrt(value_of(a)) is not None:
            a, n = ({(): _sqrt(value_of(a))} if value_of(a) else {}, ONE), n * 2
        if n.denominator != 1:
            raise NotExact('Дробная степень.')
        n = int(n)
        if abs(n) > MAX_DEGREE:
            raise CalcError('Слишком высокая степень.')
        if n < 0:
            a, n = _ratio(a[1], a[0]), -n
        out = (ONE, ONE)
        for _ in range(n):
            out = _times(out, a)
        return out
    b = exact(node[2])
    if kind in ('add', 'sub'):
        return _plus(a, b, 1 if kind == 'add' else -1)
    if kind == 'mul':
        return _times(a, b)
    if kind == 'div':
        return _times(a, _ratio(b[1], b[0]))
    raise CalcError('Неизвестная операция.')


def value_of(r):
    a, b = _number(r[0]), _number(r[1])
    return None if a is None or b is None else a / b


def _put(p, var, r):
    """Подставить дробь `r` вместо `var` в многочлен `p`."""
    out = ({}, ONE)
    powers = {0: (ONE, ONE)}
    for k, c in sorted(_by(p, var).items()):
        for i in range(1, k + 1):
            if i not in powers:
                powers[i] = _times(powers[i - 1], r)
        out = _plus(out, _times((c, ONE), powers[k]))
    return out


def put(r, var, by):
    if var not in _vars(r[0]) | _vars(r[1]):
        return r
    a, b = _put(r[0], var, by), _put(r[1], var, by)
    return _times(a, _ratio(b[1], b[0]))


def _diff(p, var):
    out = {}
    for m, c in p.items():
        powers = dict(m)
        k = powers.get(var, 0)
        if k:
            powers[var] = k - 1
            out[tuple(sorted((n, j) for n, j in powers.items() if j))] = c * k
    return out


def derivative(r, var):
    a, b = r
    return _ratio(_add(_mul(_diff(a, var), b), _mul(a, _diff(b, var)), -1), _mul(b, b))


# ─── Запись ответа ───────────────────────────────────────────────────────

def _show_poly(p):
    if not p:
        return '0'
    out = []
    for m in sorted(p, key=lambda m: (-sum(k for _, k in m), m)):
        c = p[m]
        body = '*'.join(n + ('^%d' % k if k > 1 else '') for n, k in m)
        size = abs(c)
        text = body if body and size == 1 else fmt(size) + ('*' + body if body else '')
        out.append(('- ' if c < 0 else '+ ') + text)
    text = ' '.join(out)
    return text[2:] if text.startswith('+ ') else '-' + text[2:]


def show(r):
    if isinstance(r, float):
        return fmt(r)
    if isinstance(r, Fraction):
        return fmt(r)
    value = value_of(r)
    if value is not None:
        return fmt(value)
    num, den = r
    if den == ONE:
        return _show_poly(num)
    # Без дробных коэффициентов внутри: (a - c)/(2*b), а не (0,5*a - 0,5*c)/b.
    k = math.lcm(*[c.denominator for p in r for c in p.values()])
    num, den = _scale(num, Fraction(k)), _scale(den, Fraction(k))
    g = math.gcd(*[c.numerator for p in (num, den) for c in p.values()])
    num, den = _scale(num, Fraction(1, g)), _scale(den, Fraction(1, g))
    a, b = _show_poly(num), _show_poly(den)
    return '%s/%s' % ('(%s)' % a if len(num) > 1 else a, '(%s)' % b if len(den) > 1 or '*' in b else b)


# ─── Приближённый счёт ───────────────────────────────────────────────────

def number(node, env):
    """Значение числом. Вне области определения: CalcError."""
    kind = node[0]
    try:
        if kind == 'num':
            return float(node[1])
        if kind == 'id':
            if node[1] not in env:
                raise CalcError('Неизвестно, чему равно %s.' % node[1])
            return env[node[1]]
        if kind == 'fn' and node[1] == 'diff':
            var = _over(node)
            step = 1e-5 * max(1.0, abs(env.get(var, 0.0)))
            up, down = (number(node[2][0], dict(env, **{var: env.get(var, 0.0) + k * step})) for k in (1, -1))
            return (up - down) / (2 * step)
        if kind == 'fn':
            values = [number(x, env) for x in node[2]]
            return {'min': min, 'max': max}[node[1]](values) if node[1] in ('min', 'max') else {
                'ln': math.log, 'log': math.log, 'exp': math.exp, 'abs': abs}[node[1]](values[0])
        a = number(node[1], env)
        if kind == 'neg':
            return -a
        if kind == 'root':
            return math.sqrt(a)
        b = number(node[2], env)
        out = {'add': lambda: a + b, 'sub': lambda: a - b, 'mul': lambda: a * b, 'div': lambda: a / b,
               'pow': lambda: a ** b}[kind]()
    except (ValueError, ZeroDivisionError, OverflowError):
        raise CalcError('В этой точке выражение не определено.')
    if isinstance(out, complex) or out != out or math.isinf(out):
        raise CalcError('В этой точке выражение не определено.')
    return out


def _tidy(x, most=1000, gap=1e-11):
    """Число, найденное поиском, часто точное: 6,99999999999 это 7. Случайную дробь за точную не выдаём."""
    near = Fraction(x).limit_denominator(most)
    return near if abs(float(near) - x) <= gap * max(1.0, abs(x)) else x


def _roots(p, var):
    """Действительные корни многочлена от одной буквы: точные до второй степени, дальше числом."""
    by = {k: c.get((), Fraction(0)) for k, c in _by(p, var).items()}
    low = min(by)
    out = {Fraction(0)} if low else set()
    by = {k - low: c for k, c in by.items()}
    deg = max(by)
    if deg == 1:
        out.add(-by.get(0, Fraction(0)) / by[1])
    elif deg == 2:
        a, b, c = by[2], by.get(1, Fraction(0)), by.get(0, Fraction(0))
        disc = b * b - 4 * a * c
        if disc >= 0:
            root = _sqrt(disc)
            out |= {(-b + s * (root if root is not None else math.sqrt(disc))) / (2 * a) for s in (-1, 1)}
    elif deg > 2:
        # Между соседними нулями производной корень не больше одного: ищем делением отрезка.
        turns = sorted(float(x) for x in _roots(_diff({((var, k),) if k else (): c for k, c in by.items()}, var), var))
        bound = 1 + max(abs(float(c / by[deg])) for c in by.values())

        def f(x):
            return sum(float(c) * x ** k for k, c in by.items())
        edges = [-bound] + turns + [bound]
        for x in turns:
            if abs(f(x)) < 1e-9 * max(1.0, max(abs(float(c)) for c in by.values())):
                out.add(_tidy(x))
        for lo, hi in zip(edges, edges[1:]):
            if f(lo) * f(hi) < 0:
                out.add(_tidy(_bisect(f, lo, hi)))
    # Одинаковые корни разной точности один раз.
    uniq = []
    for x in sorted(out, key=float):
        if not uniq or abs(float(x) - float(uniq[-1])) > 1e-7 * max(1.0, abs(float(x))):
            uniq.append(x)
    return uniq


def _bisect(f, lo, hi):
    sign = f(lo) > 0
    for _ in range(200):
        mid = (lo + hi) / 2
        if (f(mid) > 0) == sign:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ─── Системы ─────────────────────────────────────────────────────────────

def definitions(rows):
    """Строки «имя = выражение» → ({имя: дерево}, остальные равенства парами деревьев)."""
    defs, rest = {}, []
    for row in rows[:MAX_EQUATIONS]:
        sides = [parse(x) for x in str(row).split('=')]
        if len(sides) < 2:
            raise CalcError('В «%s» нет знака равенства.' % str(row)[:60])
        for left, right in zip(sides, sides[1:]):
            if left[0] == 'id' and left[1] not in defs and left[1] not in names(right):
                defs[left[1]] = right
            else:
                rest.append((left, right))
    return defs, rest


def unfold(node, defs):
    """Подставить определения, пока есть что подставлять. По кругу не ходим."""
    node = _slopes(node, defs)
    for _ in range(len(defs) + 1):
        if not names(node) & set(defs):
            return node
        node = _slopes(replace(node, defs), defs)
    raise CalcError('Величины определены друг через друга: это система, решай её целиком.')


def _slopes(node, defs):
    """Под знаком производной сначала раскрываем определения: d(TC)/dQ при TC = Q^2 это 2Q, а не ноль."""
    if node[0] == 'fn' and node[1] == 'diff':
        var = _over(node)
        inner = unfold(node[2][0], {n: d for n, d in defs.items() if n != var})
        if names(inner) == {n for n in names(inner) if n in _NAMES} and var not in names(inner):
            raise CalcError('Не вижу, как %s зависит от %s: дай формулу в given.' % (', '.join(sorted(names(inner))), var))
        try:
            return tree(derivative(exact(inner), var))
        except NotExact:
            return ('fn', 'diff', [inner, ('id', var)])
    return tuple(_slopes(x, defs) if isinstance(x, tuple) else [_slopes(y, defs) for y in x] if isinstance(x, list) else x
                 for x in node)


def tree(r):
    """Дробь многочленов → дерево: чтобы подставить её в другую запись."""
    def poly(p):
        out = ('num', Fraction(0))
        for m, c in p.items():
            term = ('num', c)
            for n, k in m:
                term = ('mul', term, ('pow', ('id', n), ('num', Fraction(k))))
            out = ('add', out, term)
        return out
    return ('div', poly(r[0]), poly(r[1]))


def solve(rows, find=()):
    """Решить систему. → {'solutions': [{имя: Fraction | float | дробь}], 'free': [буквы без значения]}."""
    pairs, dens = [], []
    try:
        defs = definitions(rows)[0]
    except CalcError:
        defs = {}
    for row in rows:
        trees = [_slopes(parse(x), defs) for x in str(row).split('=')]
        sides = [exact(t) for t in trees]
        dens += [exact(d)[0] for t in trees for d in _divisors(t)]
        if len(sides) < 2:
            raise CalcError('В «%s» нет знака равенства.' % str(row)[:60])
        pairs += list(zip(sides, sides[1:]))
    if len(pairs) > MAX_EQUATIONS:
        raise CalcError('Слишком много равенств сразу.')
    equations = [_plus(a, b, -1)[0] for a, b in pairs]
    lone = {m[0][0] for a, _ in pairs for m in a[0] if a[1] == ONE and len(a[0]) == 1 and len(m) == 1 and m[0][1] == 1}
    out, find = [], [n for x in find for n in names(parse(x))]
    _eliminate([e for e in equations if e], {}, lone | set(find) | ({True} if find else set()), out)
    good = []
    for sol in out:
        try:
            if all(_alive(d, sol) for d in dens) and sol not in good:
                good.append(sol)
        except CalcError:
            continue
    free = sorted({n for sol in good for r in sol.values() if isinstance(r, tuple) for p in r for n in _vars(p)})
    return {'solutions': good, 'free': free}


def at(text, sol):
    """Выражение в найденном решении системы."""
    node = parse(text)
    if any(isinstance(sol.get(n), float) for n in names(node)):
        return fmt(_tidy(number(node, {n: float(x) for n, x in sol.items() if not isinstance(x, tuple)})))
    node = replace(node, {n: tree(x) if isinstance(x, tuple) else ('num', Fraction(x)) for n, x in sol.items()})
    try:
        return show(exact(node))
    except NotExact:
        return fmt(number(node, {}))


def roots(rows, goals=()):
    """Положительные корни уравнения с корнем, логарифмом или min: одно неизвестное после подстановки определений.
    → [{имя: значение, …}], пусто, если неизвестных больше одного."""
    defs, rest = definitions(rows)
    pairs = [('sub', unfold(a, defs), unfold(b, defs)) for a, b in rest]
    pairs = [p for p in pairs if names(p)]
    unknown = set().union(*[names(p) for p in pairs]) if pairs else set()
    if len(unknown) != 1:
        return []
    var = unknown.pop()

    def f(x, node=pairs[0]):
        try:
            return number(node, {var: x})
        except CalcError:
            return math.nan
    # Шаг по порядкам величины: корни задач лежат от сотых до миллионов
    xs = [10 ** (-3 + 9 * i / GRID) for i in range(GRID + 1)]
    ys = [f(x) for x in xs]
    found = [x for x, y in zip(xs, ys) if y == 0]
    found += [_bisect(f, a, b) for a, b, ya, yb in zip(xs, xs[1:], ys, ys[1:]) if ya * yb < 0]
    out = []
    for x in found:
        x = _tidy(x, 1000, 1e-8)
        if any(not abs(f(float(x), p)) < 1e-5 * max(1.0, abs(float(x))) for p in pairs) or any(
                abs(float(x) - float(o[0])) < 1e-6 * max(1.0, abs(float(x))) for o in out):
            continue
        row = {var: fmt(x)}
        for name, node in list(defs.items()) + [(g, parse(g)) for g in goals]:
            try:
                row[name] = fmt(_tidy(number(unfold(node, defs), {var: float(x)}), 1000, 1e-8))
            except CalcError:
                continue
        out.append((x, row))
    return [row for _, row in out[:4]]


def along(defs, rest, var):
    """Условия поиска максимума, записанные равенством. Ограничение вида 2x + 5y = 120 выражаем через `var` и добавляем к
    определениям; «MR = MC» между уже известными величинами это условие оптимума, поиску оно не нужно."""
    defs = dict(defs)
    for a, b in rest:
        if a[0] == 'id' and b[0] == 'id' and {a[1], b[1]} <= set(defs):
            continue
        node = unfold(('sub', a, b), defs)
        other = names(node) - {var}
        if len(other) != 1 or var not in names(node):
            raise CalcError('Для max и min условия нужны вида «величина = выражение».')
        name = other.pop()
        top = exact(node)[0]
        by = _by(top, name)
        if max(by) != 1 or _number(by[1]) is None:
            raise CalcError('Вырази %s через %s сам: ограничение не прямая.' % (name, var))
        defs[name] = tree(_ratio(_scale(by.get(0, {}), -1), by[1]))
    return defs


def _alive(den, sol):
    """Знаменатель исходного равенства при этом решении не ноль."""
    r = (den, ONE)
    if any(isinstance(sol.get(n), float) for n in _vars(den)):
        return True
    for name, value in sol.items():
        r = put(r, name, value if isinstance(value, tuple) else ({(): value} if value else {}, ONE))
    return bool(r[0])


def _parameter(name, wanted):
    """Буква, через которую выражают ответ. Если сказано, что найти, параметры все остальные буквы."""
    return name not in wanted and (True in wanted or (len(name) == 1 and name.islower()))


def _eliminate(equations, found, wanted, out):
    if len(out) >= 4:
        return
    equations = [e for e in equations if e]
    if any(_number(e) is not None for e in equations):
        return                                   # получилось «5 = 0»: решений нет
    if not equations:
        out.append(_settle(found))
        return
    # Что выразить: величину, что стоит слева или нужна в ответе; a, b, c, t обычно параметры и идут последними.
    best = None
    for i, e in enumerate(equations):
        for var in _vars(e):
            by = _by(e, var)
            if max(by) != 1:
                continue
            letter = _parameter(var, wanted)
            if not all(_parameter(n, wanted) for n in _vars(by[1])):
                continue                         # делить на неизвестную нельзя: потеряем её нулевое значение
            rank = (letter, _number(by[1]) is None, var not in wanted, len(e), var)
            if best is None or rank < best[0]:
                best = (rank, i, var, by)
    if best is not None:
        _, i, var, by = best
        r = _ratio(_scale(by.get(0, {}), -1), by[1])
        rest = [_put(e, var, r)[0] for j, e in enumerate(equations) if j != i]
        _eliminate(rest, dict(found, **{var: r}), wanted, out)
        return
    e = min(equations, key=lambda e: (len(_vars(e)), len(e)))
    if len(_vars(e)) != 1:
        raise CalcError('Эту систему точно не решаю: подставь одно в другое или дай числа вместо букв.')
    var = next(iter(_vars(e)))
    for root in _roots(e, var):
        if isinstance(root, float):
            root = Fraction(root).limit_denominator(10 ** 9)
            _eliminate([_nearly(_put(x, var, ({(): root} if root else {}, ONE))[0]) for x in equations if x is not e],
                       dict(found, **{var: float(root)}), wanted, out)
        else:
            _eliminate([_put(x, var, ({(): root} if root else {}, ONE))[0] for x in equations if x is not e],
                       dict(found, **{var: root}), wanted, out)


def _nearly(p):
    """После подстановки приближённого корня остаток порядка 1e-6 это ноль."""
    n = _number(p)
    return {} if n is not None and abs(n) < Fraction(1, 10 ** 5) else p


def _settle(found):
    """Обратная подстановка: каждая величина через свободные буквы или числом."""
    rough = {n for n, r in found.items() if isinstance(r, float)}
    out = {n: ({(): Fraction(r).limit_denominator(10 ** 12)} if r else {}, ONE) if isinstance(r, float)
           else ({(): r} if r else {}, ONE) if isinstance(r, Fraction) else r for n, r in found.items()}
    for _ in range(len(out)):
        for name in out:
            for var in (_vars(out[name][0]) | _vars(out[name][1])) & set(out) - {name}:
                if var in rough:
                    rough.add(name)
                out[name] = put(out[name], var, out[var])
    done = {}
    for name, r in out.items():
        value = value_of(r)
        done[name] = r if value is None else float(value) if name in rough else value
    return done


# ─── Наибольшее и наименьшее, интеграл ───────────────────────────────────

def _edge(value, defs):
    """Край отрезка: число или None."""
    if value in (None, ''):
        return None
    if isinstance(value, (int, float, Fraction)) and not isinstance(value, bool):
        return Fraction(value)
    got = value_of(exact(unfold(parse(value), defs)))
    if got is None:
        raise CalcError('Край отрезка нужен числом.')
    return got


def extremum(goal, var, defs, low=None, high=None, whole=False, least=False):
    """Наибольшее (`least` — наименьшее) значение `goal` по `var` на отрезке.

    → {'at': [точки], 'value', 'exact', 'edges': [(край, значение)], 'from', 'to', 'note'}.
    """
    node = unfold(parse(goal), {n: d for n, d in defs.items() if n != var})
    extra = names(node) - {var}
    if var not in names(node):
        raise CalcError('В выражении нет %s.' % var)
    a, b = _edge(low, defs), _edge(high, defs)
    note = ''
    if a is None:
        a, note = Fraction(0), 'Нижний край не задан, взял 0.'
    if b is not None and b < a:
        raise CalcError('Отрезок пустой: верхний край меньше нижнего.')
    if extra:
        return _with_letters(node, var, least)
    sign = -1 if least else 1
    try:
        r = exact(node)
    except NotExact:
        r = None
    if r is not None and _number(r[1]) is not None:
        got = _of_poly(_scale(r[0], 1 / _number(r[1])), var, a, b, whole, sign)
    else:
        got = _of_grid(node, var, a, b, whole, sign)
    got.update({'from': a, 'to': b, 'note': ' '.join(x for x in (note, got.get('note', '')) if x)})
    return got


def _with_letters(node, var, least):
    """С буквами-параметрами: точка, где производная равна нулю, и значение в ней."""
    r = exact(node)
    if var in _vars(r[1]):
        raise CalcError('С буквами умею только многочлен: подставь числа.')
    slope = derivative(r, var)
    by = _by(slope[0], var)
    if max(by) != 1:
        raise CalcError('С буквами умею только параболу: подставь числа.')
    at = _ratio(_scale(by.get(0, {}), -1), by[1])
    second = _ratio(by[1], slope[1])
    value = value_of(second)
    note = 'Это вершина параболы; край отрезка и знак проверь отдельно.'
    if value is None:
        note += ' Ветви смотрят %s, только если %s < 0.' % ('вниз', show(second))
    elif (value > 0) != least:
        note += ' Внимание: здесь %s.' % ('минимум, а не максимум' if value > 0 else 'максимум, а не минимум')
    return {'at': [at], 'value': put(r, var, at), 'exact': True, 'edges': [], 'note': note}


def _of_poly(p, var, a, b, whole, sign):
    def f(x):
        return sum((c.get((), 0) * (x ** k) for k, c in _by(p, var).items()), Fraction(0))
    if b is None:
        top = max(_by(p, var))
        if top and sign * _by(p, var)[top][()] > 0:
            return {'at': [], 'value': None, 'exact': True, 'edges': [(a, f(a))],
                    'note': 'Верхний край не задан, а значение растёт без границы.' if sign > 0
                    else 'Верхний край не задан, а значение падает без границы.'}
    points = {a} | ({b} if b is not None else set())
    slope = _diff(p, var)
    for x in (_roots(slope, var) if _vars(slope) else []):
        x = x if isinstance(x, Fraction) else Fraction(x).limit_denominator(10 ** 9)
        points |= {Fraction(math.floor(x)), Fraction(math.ceil(x))} if whole else {x}
    if whole:
        points = {q for x in points for q in (Fraction(math.floor(x)), Fraction(math.ceil(x)))}
    points = sorted(x for x in points if x >= a and (b is None or x <= b))
    if not points:
        raise CalcError('На отрезке нет целых точек.')
    best = max(sign * f(x) for x in points)
    at = [x for x in points if sign * f(x) == best]
    rough = any(x.denominator > 10 ** 6 for x in at)
    note = 'Функция постоянна: подходит любая точка отрезка.' if not _vars(slope) and not slope else ''
    return {'at': [float(x) if rough else x for x in at], 'value': float(sign * best) if rough else sign * best,
            'exact': not rough, 'edges': [(x, f(x)) for x in (a, b) if x is not None], 'note': note}


def _of_grid(node, var, a, b, whole, sign):
    def f(x):
        try:
            return sign * number(node, {var: float(x)})
        except CalcError:
            return -math.inf
    if b is None:
        raise CalcError('Задай верхний край отрезка (to): для корней, дробей и min/max ищу на отрезке.')
    if whole:
        points = [Fraction(n) for n in range(math.ceil(a), math.floor(b) + 1)]
        if len(points) > GRID * 5:
            raise CalcError('Слишком длинный отрезок для перебора целых.')
        if not points:
            raise CalcError('На отрезке нет целых точек.')
        rows = [(f(x), x) for x in points]
    else:
        step = (b - a) / GRID
        xs = [float(a + step * i) for i in range(GRID + 1)]
        ys = [f(x) for x in xs]
        rows = [(ys[0], a), (ys[-1], b)]
        for i in range(1, GRID):
            if ys[i] >= ys[i - 1] and ys[i] >= ys[i + 1] and ys[i] > -math.inf:
                x = _golden(f, xs[i - 1], xs[i + 1])
                tidy = _tidy(x, 100, 1e-7)      # точка максимума ищется грубее самого значения
                rows.append((max(f(x), f(tidy)), tidy if f(tidy) >= f(x) - 1e-9 * max(1, abs(f(x))) else x))
    best = max(y for y, _ in rows)
    if best == -math.inf:
        raise CalcError('На этом отрезке выражение не определено.')
    at = []
    for y, x in sorted(rows, key=lambda r: float(r[1])):
        if y >= best - 1e-7 * max(1.0, abs(best)) and not (at and abs(float(x) - float(at[-1])) < 1e-6 * max(1.0, abs(float(x)))):
            at.append(x)
    note = 'Посчитано числом, а не выведено.'
    if len(at) > 4:
        at, note = [at[0], at[-1]], note + ' Наибольшее держится на целом участке, показаны его края.'
    return {'at': at, 'value': _tidy(sign * best), 'exact': False,
            'edges': [(x, _tidy(sign * f(x))) for x in (a, b) if f(x) > -math.inf], 'note': note}


def _golden(f, lo, hi):
    k = (math.sqrt(5) - 1) / 2
    c, d = hi - k * (hi - lo), lo + k * (hi - lo)
    fc, fd = f(c), f(d)
    for _ in range(90):
        if fc >= fd:
            hi, d, fd = d, c, fc
            c = hi - k * (hi - lo)
            fc = f(c)
        else:
            lo, c, fc = c, d, fd
            d = lo + k * (hi - lo)
            fd = f(d)
    return (lo + hi) / 2


def integral(goal, var, defs, low, high):
    """Площадь под графиком: TC из MC, излишек потребителя. Верхний край может быть буквой."""
    r = exact(unfold(parse(goal), {n: d for n, d in defs.items() if n != var}))
    if var in _vars(r[1]):
        raise CalcError('Интеграл беру только от многочлена.')
    total = {}
    for m, c in r[0].items():
        powers = dict(m)
        k = powers.get(var, 0)
        powers[var] = k + 1
        total[tuple(sorted(powers.items()))] = c / (k + 1)
    whole = (total, r[1])
    ends = [exact(unfold(parse(x), {n: d for n, d in defs.items() if n != var})) for x in (low or '0', high or var)]
    return _plus(put(whole, var, ends[1]), put(whole, var, ends[0]), -1)


def same(left, right):
    """Равны ли два дерева при всех значениях букв: True, False или None, если точно не решить."""
    try:
        return not _plus(exact(left), exact(right), -1)[0]
    except NotExact:
        pass
    a, b = left, right
    letters, seen = sorted(names(a) | names(b)), 0
    for values in itertools.islice(itertools.product((0.7, 1.9, 3.1), repeat=len(letters)), 40):
        env = dict(zip(letters, values))
        try:
            x, y = number(a, env), number(b, env)
        except CalcError:
            continue
        seen += 1
        if abs(x - y) > 1e-7 * max(1.0, abs(x), abs(y)):
            return False
    return True if seen >= 3 or (not letters and seen) else None


# ─── Выкладки ученика по строкам ─────────────────────────────────────────

MAX_STEPS = 25
STEPS_SECONDS = 1.5


def _standard(rows):
    """Что следует из определений при одной кривой спроса и одних издержках: {имя: дробь} и дробь MC для проверки TC."""
    demand, defs, twice = [], {}, set()       # twice: одна буква с разными формулами, определять по ней нечего
    for row in rows:
        try:
            row = re.sub(r'\bQ[_^]?\{?[dD]\}?(?![A-Za-z\d])', 'Q', str(row))
            pair = [parse(x) for x in row.split('=')]
            if len(pair) != 2:
                continue
            if pair[0][0] == 'id':
                twice |= {pair[0][1]} if defs.get(pair[0][1], pair[1]) != pair[1] else set()
                defs[pair[0][1]] = pair[1]
            if names(pair[0]) | names(pair[1]) == {'P', 'Q'}:
                curve = solve([row], ['P'])['solutions'][0]['P']
                demand += [curve] if curve not in demand else []
        except (CalcError, ZeroDivisionError, IndexError, KeyError):
            continue
    out, q = {}, exact(('id', 'Q'))
    if len(demand) == 1 and isinstance(demand[0], tuple):
        out['P'], out['TR'] = demand[0], _times(demand[0], q)
        out['MR'] = derivative(out['TR'], 'Q')
    costs = {}
    for name in ('TC', 'MC'):
        if name in defs and name not in twice and names(defs[name]) <= {'Q'} and (name == 'MC' or names(defs[name])):
            try:
                costs[name] = exact(defs[name])
            except NotExact:
                pass
    if 'TC' in costs:
        out['MC'] = derivative(costs['TC'], 'Q')
        out['AC'] = out['ATC'] = _times(costs['TC'], _ratio(q[1], q[0]))
    return out, costs.get('MC')


_ARROW = re.compile(r'\\(?:Rightarrow|Longrightarrow|implies|to|iff|Leftrightarrow|rightarrow)\b|\\q?quad\b|=>|⇒|→|⇔|\n')
_ABOUT = re.compile(r'\\approx\b|≈')


def split_lines(lines):
    """Строки ученика → равенства по одному: «90 - 3P = 20 ⇒ P = 70/3, Q = 20» это три равенства."""
    out = []
    for line in lines:
        for part in _ARROW.split(_digits(str(line))):
            for row in re.split(r'[,;.]\s+(?=[^,;=]{1,30}=)|:\s+(?=[A-Za-z\\][^=]{0,30}=)', part.replace('\\ ', ' ')):
                row = re.sub(r'^(?:\(\d{1,2}[).]\s+(?=[A-Za-z\\])|\d{1,2}\)\s+|\d{1,2}[:.]\s+(?=\D))', '', row.strip(' .,;$'))   # «2) Q = 20», «4) 100 - 2Q = 20»
                row = re.sub(r':\s*(?:счёт верен|верно|неверно|новое|переписано|не сходится|не разобрал)\b.*$', '', row)   # наш же ответ вернули как строку
                if '=' in row or _ABOUT.search(row):
                    out.append(row)
    return out[:MAX_STEPS]


def _fits(row, solutions, defs):
    """Как строка ладит с уже известным: 'yes', 'no' или 'new' (сама по себе не следует). И верные ветви."""
    sides = [_slopes(parse(x), defs) for x in _ABOUT.sub('=', row).split('=')]
    if len(sides) < 2:
        raise CalcError('Нет знака равенства.')
    pairs, seen = list(zip(sides, sides[1:])), set()
    for sol in solutions:
        state = 'yes'
        for left, right in pairs:
            r = _plus(exact(left), exact(right), -1)
            for name, value in sol.items():
                if isinstance(value, float):
                    value = Fraction(value).limit_denominator(10 ** 9)
                r = put(r, name, value if isinstance(value, tuple) else ({(): value} if value else {}, ONE))
            gap = value_of(r)
            if gap is None:
                state = 'new' if state == 'yes' else state
            elif gap and abs(gap) > _slack(row, _size(right)):
                state = 'no'
        seen.add(state)
    return 'yes' if 'yes' in seen else 'new' if 'new' in seen or not solutions else 'no'


def _size(node):
    """Число справа, если там число: от него считаем, насколько могло увести округление."""
    try:
        return value_of(exact(node)) or Fraction(0)
    except CalcError:
        return Fraction(0)


def _slack(row, size=Fraction(0)):
    """Ученик округлил до сотых: разница в половину последнего знака не ошибка. Со знаком «≈» округлены и сами
    слагаемые: 1,667/0,333 ≈ 5 верно, хотя деление даёт 5,006. `size`: сколько вышло."""
    tails = [len(x) for x in re.findall(r'\d[.,](\d+)', row)]
    if _ABOUT.search(row):
        shown = re.findall(r'(\d+)[.,](\d+)', row)
        blur = sum(Fraction(1, 2 * 10 ** len(b)) / Fraction('%s.%s' % (a, b)) for a, b in shown if Fraction('%s.%s' % (a, b)))
        return (Fraction(1, 10 ** min(tails)) if tails else Fraction(1)) + abs(size) * min(blur, Fraction(1, 50))
    return Fraction(1, 2 * 10 ** min(tails)) if tails else Fraction(1, 10 ** 6)


_DEMAND, _SUPPLY = {'Qd', 'Q_d', 'QD', 'Q_D', 'D'}, {'Qs', 'Q_s', 'QS', 'Q_S', 'S'}


def _market(sides, known):
    """Ученик назвал цену, при которой спрос не равен предложению: «P = 50» при Qd = 100 - P и Qs = P - 20."""
    if len(sides) != 2 or sides[0] != ('id', 'P') or names(sides[1]):
        return {}
    price, at = exact(sides[1]), {}
    for row in known:
        try:
            left, right = [parse(x) for x in row.split('=')][:2]
            if left[0] == 'id' and names(right) == {'P'}:
                at['спрос' if left[1] in _DEMAND else 'предложение' if left[1] in _SUPPLY else left[1]] = put(exact(right), 'P', price)
        except (CalcError, ValueError):
            continue
    if 'спрос' in at and 'предложение' in at and _plus(at['спрос'], at['предложение'], -1)[0]:
        return {'rule': 'при этой цене спрос %s, а предложение %s: равновесие это только с налогом, квотой или заданной ценой'
                        % (show(at['спрос']), show(at['предложение']))}
    return {}


def _rule(sides, known):
    """Узнать условие P = MC, даже записанное формулами: монополиста так решают по ошибке чаще всего."""
    market = _market(sides, known)
    if market:
        return market
    std, slope = _standard(known)
    slope, price = std.get('MC', slope), std.get('P')
    named = [n[1] if n[0] == 'id' else '' for n in sides[:2]]

    def like(i, name, value):
        return named[i] == name or (value is not None and not _plus(exact(sides[i]), value, -1)[0])
    try:
        if len(sides) == 2 and any(like(i, 'P', price) and like(1 - i, 'MC', slope) for i in (0, 1)):
            return {'rule': 'это P = MC: верно только для ценополучателя, у монополиста MR = MC'}
    except CalcError:
        pass
    return {}


def _head(line):
    """Первое равенство цепочки: «T = 3125/7 ≈ 446,4» запоминаем точным, округление уже сверено."""
    return '='.join(_ABOUT.sub('=', line).split('=')[:2])


def steps(lines, given=()):
    """Строки ученика по порядку до первой ошибки.

    → {'lines': [{'line', 'verdict', 'must'?}], 'first_error': номер с единицы или None}.
    «неверно» это ошибка в самой строке, «не сходится» спорит с прежними строками.
    Верна строка, которая следует из условия и прежних строк. Новое равенство (условие максимума,
    обозначение) принимаем и помечаем: из данных оно не следует, смысл проверяет помощник.
    """
    with budget(STEPS_SECONDS):
        return _steps(split_lines(lines), [str(x) for x in given if str(x).strip()])


def _steps(lines, known):
    out = []
    for n, line in enumerate(lines, 1):
        row = {'line': line}
        out.append(row)
        row.update(_judged(line, known))
        if row['verdict'] in ('неверно', 'не сходится'):
            return {'lines': out, 'first_error': n, 'later': [x for x in lines[n:] if _wrong_alone(x)]}
        if row['verdict'] == 'переписано':
            # Та же буква с другой формулой: налог сдвинул предложение либо ошибка в раскрытии скобок. Дальше идём с новой.
            known = [x for x in known if x.split('=')[0].strip() != line.split('=')[0].strip()] + [_head(line)]
        elif row['verdict'] == 'новое' or row.pop('keep', False):
            known.append(_head(line))
    return {'lines': out, 'first_error': None}


def _judged(line, known):
    """Приговор строке. Неясную запись и честное округление («90250/15 = 6017») ошибкой не называем."""
    try:
        got = _step(line, known)
    except (CalcError, ZeroDivisionError, OverflowError, RecursionError):
        return {'verdict': 'не разобрал'}
    if got['verdict'] in ('неверно', 'не сходится') and ('%' in line or re.search(r'(?<![\d.,])[1-9]\d{0,2}[.,]\d\d0(?!\d)', line)):
        return {'verdict': 'не разобрал'}        # «108 + 116 = 224%», «11,000/1,1»: проценты или доли, 11 или 11 000
    if got == {'verdict': 'неверно'} and not _ABOUT.search(line):
        parts = line.split('=')
        parts = parts[1:] if re.fullmatch(r'\s*\\?[A-Za-z][\w^*{}]*\s*', parts[0]) else parts
        if len(parts) > 1 and all(_try(x) and not _try(x)[0] for x in parts) and not _wrong(parts):
            return {'verdict': 'новое'}
    return got


def _wrong_alone(line):
    """Строка после первой ошибки неверна сама по себе: «120/4 = 40» не зависит от того, что было выше."""
    return not all(_PLAIN.match(x) for x in line.split('=')) and _judged(line, [])['verdict'] == 'неверно'


def _defined(name, node, known):
    """Сходится ли формула величины с её определением: True, False (сверить не с чем) или строка «как должно быть»."""
    must, slope = _standard(known)
    got = exact(_slopes(node, {}))
    if name == 'TC' and slope is not None and _vars(got[0]) == {'Q'}:       # «TC = 2700» это значение, а не формула
        must_be = derivative(got, 'Q')
        if _vars(must_be[0]) and not _vars(slope[0]):
            return False                         # «MC = 70 при Q = 5» тоже значение
        if _plus(must_be, slope, -1)[0]:
            return 'производная TC по Q должна быть %s, TC это площадь под MC плюс FC' % show(slope)
        return False
    if name == 'P' or name not in must:
        return False
    if not _plus(got, must[name], -1)[0]:
        return True
    return '%s = %s' % (name, show(must[name])) if _vars(got[0]) == {'Q'} else False


#: Формула в строке прозы: «Спрос Qd = 50 - P, предложение …» → «Qd = 50 - P,».
_FORMULA = re.compile(r'[A-Za-z\d(\\$√π][^А-Яа-яЁё\n=]*(?:=|≈)[^А-Яа-яЁё\n]*')


#: Одинокая русская «х» или «Р» рядом со знаком или числом это буква формулы, а не предлог.
_LONE = re.compile(r'(?<![А-Яа-яЁёA-Za-z])[АВСЕКМНОРТХаеорсху](?=\s*[=+*/·×^²³]|_)|'
                   r'(?:(?<=[=+*/·×^(\d])|(?<=[=+*/·×^(] ))[АВСЕКМНОРТХаеорсху](?![А-Яа-яЁё])')
_HEADING = re.compile(r'((?:вариант|случай|пункт|шаг|задача|задание)\w*\s*№?\s*\d{1,2})\s*[:.)]', re.I)
#: После формулы стоит единица, а счёт продолжается: «5 руб. × 3». Последняя часть обрезана, судить её нельзя.
_GOES_ON = re.compile(r'(?:(?:руб|шт|ед|чел|млн|тыс|млрд|мин|час|кг|тонн|д\.? ?е|у\.? ?е|мес|лет|год|проц)[а-яё]*[./² ]*)+\)?'
                      r'\s*[×·*/+\-−^]\s*[\d(A-Za-z]', re.I)


_SCALE = re.compile(r'(?:тыс|млн|млрд|миллион|миллиард)', re.I)
_ALONE = re.compile(r'\s*\(?\d+(?:[.,]\d+)?\)?\s*[=≈]')


def written(text):
    """Равенства, выписанные в тексте. Обрывок без начала или конца («руб. × 1,15 = …») не берём."""
    text = _LONE.sub(lambda m: m.group(0).translate(_TWINS), _HEADING.sub(r'\1\n', str(text or '')))
    rows = []
    for m in _FORMULA.finditer(text):
        row, before = m.group(0), text[:m.start()].rstrip(' \t')
        if before.endswith(('-', '−')) and len(before) < m.start():
            pass                                 # «- 10*3000 = 30000»: тире или пункт списка, а не минус
        elif before.endswith(('-', '−')):
            if before[:-1].rstrip(' \t')[-1:] not in ('', '\n', ',', ';', ':', '.', '⇒', '→', '>'):
                continue
            row = '-' + row
        elif before.endswith(tuple('+*/×·∙^≈=%)]_{}')):
            continue
        if _GOES_ON.match(text, m.end()) or _SCALE.match(text, m.end()):
            row = row[:max(row.rfind('='), row.rfind('≈'))]
        if re.search(r'[А-Яа-яЁё]$', before) and _ALONE.match(row):
            row = _ALONE.sub('', row, count=1)       # «Год 1 = 30», «15 % от 400 = 60»: число слева относится к слову, а не к счёту
        if '=' in row or '≈' in row:
            rows.append(row)
    return split_lines(rows)


_AGREES = re.compile(r'\b(?:верн|правильн|корректн)|\bправ(?:а|ы)?\b|\bда,', re.I)
_DISAGREES = re.compile(r'\bне\s?(?:верн|прав|корректн)|ошиб|\bне\b|\bесли\b|\bвместо\b', re.I)


def misfit(piece, known):
    """Формула TR, MR, MC, TC или AC в тексте помощника, которая спорит с определением: (строка, как должно быть).
    Повторить формулу ученика можно: иначе о его ошибке не поговорить. Назвать её верной нельзя."""
    agrees = _AGREES.search(piece) and not _DISAGREES.search(piece)
    for line in written(piece):
        try:
            sides = [parse(x) for x in line.split('=')]
            for left, right in zip(sides, sides[1:]):
                if left[0] == 'id':
                    must = _defined(left[1], right, known)
                    if isinstance(must, str) and (agrees or not _quoted(left[1], right, known)):
                        return line, must
        except (CalcError, ZeroDivisionError, OverflowError, RecursionError):
            continue
    return None


def _quoted(name, right, known):
    """Есть ли у ученика строка «name = right»."""
    for row in known:
        try:
            sides = [parse(x) for x in row.split('=')]
        except CalcError:
            continue                             # одна непонятная строка условия не выключает сверку остальных
        if any(a == ('id', name) and same(b, right) for a, b in zip(sides, sides[1:])):
            return True
    return False


def _step(line, known):
    sides = [parse(x) for x in _ABOUT.sub('=', line).split('=')]
    name = sides[0][1] if sides[0][0] == 'id' else ''
    fact = False                                 # определение величины (MR, TR, AC) сошлось
    if len(sides) >= 2 and name:
        fact = _defined(name, sides[1], known)
        if isinstance(fact, str):
            return {'verdict': 'неверно', 'must': fact}
    solutions, defs = [{}], {}
    if known:
        solutions = solve(known)['solutions']
        defs = definitions(known)[0]
    state = _fits(line, solutions, defs)
    if state == 'yes':
        return {'verdict': 'верно'}
    if state == 'new':
        if solve(known + [_head(line)])['solutions']:
            return {'verdict': 'верно', 'keep': True} if fact else dict({'verdict': 'новое'}, **_rule(sides, known))
        return {'verdict': 'не сходится', 'must': 'противоречит прежним строкам и условию'}
    before = [x for x in known if name and x.split('=')[0].strip() == line.split('=')[0].strip()]
    if before and _vars(exact(sides[1])[0]) | _vars(exact(sides[1])[1]):
        return {'verdict': 'переписано', 'was': before[-1]}
    values = sorted({show(s[name]) for s in solutions if name in s})
    if values:       # у той же буквы было другое число: ошибка счёта либо уже другой случай, фирма, период
        return {'verdict': 'не сходится', 'must': '%s = %s' % (name, ' или '.join(values))}
    # Ошибка в самой строке, только если она не сходится и в одиночку: «24 - 2z = w» может быть о другой фирме.
    if known and _fits(line, [{}], {}) != 'no':
        return {'verdict': 'не сходится', 'must': 'противоречит прежним строкам и условию'}
    return {'verdict': 'неверно'}
