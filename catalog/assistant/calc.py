"""Безопасный калькулятор помощника: без eval, точные дроби (fractions.Fraction).

Что умеет: числа (целые, десятичные через точку или запятую), дроби, + - * / ^,
скобки, корень (`√9`, `sqrt(9)`, только точный), проценты (`20%` = 1/5), неявное умножение
(`2P`, `3(x+1)`), простой LaTeX (`\\frac{1}{2}`, `\\sqrt{9}`, `\\cdot`); проверка
равенства `a = b`; линейное и квадратное уравнение от одной переменной.

Границы: выражение до 200 знаков, степень по модулю до 10, числа и промежуточные
результаты по модулю до 1e12, вложенность скобок до 20. Всё остальное: CalcError.

Зачем: в проверке, споре и намёке сервер сам считает арифметику ИЗ ЗАПИСИ УЧЕНИКА и
кладёт модели готовые факты (`facts`), а модель их не пересчитывает. Факты не считают
ничего, чего ученик не написал: итоговый ответ задачи отсюда не утекает.
"""
import math
import re
from fractions import Fraction

MAX_LEN = 200
MAX_POWER = 10
MAX_ABS = 10 ** 12
MAX_DEPTH = 20
MAX_FACTS = 6
#: Их умеет `algebra`; здесь, в проверке записи ученика, функции не считаем.
REAL_FUNCS = {'max', 'min', 'ln', 'log', 'exp', 'abs', 'diff'}
FUNCS = {'max', 'min', 'ln', 'log', 'exp', 'abs', 'sin', 'cos'}

_NORM = str.maketrans({'−': '-', '–': '-', '—': '-', '×': '*', '·': '*', '⋅': '*', '∙': '*',
                       '÷': '/', ':': '/', '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
                       '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9', '²': '^2', '³': '^3'})
_TOKEN = re.compile(r'\s*(?:(?P<num>\d+(?:[.,]\d+)?)|(?P<id>[A-Za-z](?:_?[A-Za-z0-9]){0,13})|'
                    r'(?P<op>[-+*/^()%√;]))')


class CalcError(ValueError):
    """Не выражение, вне границ или не поддержано."""


_LATEX = ((re.compile(r'\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}'), r'((\1)/(\2))'),
          (re.compile(r'\\sqrt\s*\{([^{}]*)\}'), r'√(\1)'))
_LATEX_WORDS = ((re.compile(r'\\(?:cdot|times)\b'), '*'), (re.compile(r'\\(?:left|right)\b'), ''),
                (re.compile(r'\{,\}'), '.'), (re.compile(r'\\[,;! ]'), ''),
                (re.compile(r'\^\{([^{}]*)\}'), r'^(\1)'), (re.compile(r'\bsqrt\b', re.I), '√'))


def _norm(text):
    text = str(text or '').translate(_NORM)
    if '\\' in text or '{' in text or 'sqrt' in text.lower():
        for _ in range(4):  # вложенные дроби и корни разворачиваются изнутри наружу
            for rx, to in _LATEX:
                text = rx.sub(to, text)
        for rx, to in _LATEX_WORDS:
            text = rx.sub(to, text)
    return text.strip()


#: Величина словом: profit, revenue, Q_total. Только в точном счёте (funcs=True).
WORD = re.compile(r'[A-Za-z][a-z]{3,11}\d?|[A-Za-z]{1,3}\d?_[A-Za-z\d]{1,10}')


def _check(value):
    if abs(value.numerator) > MAX_ABS * value.denominator or value.denominator > MAX_ABS:
        raise CalcError('Число вне границ.')
    return value


def _tokens(text, funcs=False, limit=MAX_LEN):
    if len(text) > limit:
        raise CalcError('Слишком длинное выражение.')
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise CalcError('Непонятный знак.')
        pos = m.end()
        if m.group('num'):
            out.append(('num', _check(Fraction(m.group('num').replace(',', '.')))))
        elif m.group('id'):
            name = m.group('id')
            if funcs and name.lower() in REAL_FUNCS:
                out.append(('fn', name.lower()))
                continue
            if name.lower() in FUNCS or len(name.replace('_', '')) > 3 and not (funcs and WORD.fullmatch(name)):
                raise CalcError('Функции и слова не считаю.')
            out.append(('id', name))
        else:
            out.append(('op', m.group('op')))
    if not out:
        raise CalcError('Пусто.')
    return out


class _Parser:
    """Рекурсивный спуск в дерево из кортежей. Никакого eval."""

    def __init__(self, tokens):
        self.t, self.i, self.depth = tokens, 0, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, op=None):
        tok = self.peek()
        if tok[0] is None or (op and tok != ('op', op)):
            raise CalcError('Выражение оборвано.')
        self.i += 1
        return tok

    def parse(self):
        node = self.expr()
        if self.i != len(self.t):
            raise CalcError('Лишнее в конце.')
        return node

    def expr(self):
        node = self.term()
        while self.peek() in (('op', '+'), ('op', '-')):
            op = self.take()[1]
            node = ('add' if op == '+' else 'sub', node, self.term())
        return node

    def term(self):
        node = self.unary()
        while True:
            tok = self.peek()
            if tok in (('op', '*'), ('op', '/')):
                self.take()
                node = ('mul' if tok[1] == '*' else 'div', node, self.unary())
            elif tok[0] in ('id', 'num', 'fn') or tok in (('op', '('), ('op', '√')):
                node = ('mul', node, self.power())  # неявное умножение: 2P, 3(x+1)
            else:
                return node

    def unary(self):
        if self.peek() in (('op', '-'), ('op', '+')):
            sign = self.take()[1]
            node = self.unary()
            return ('neg', node) if sign == '-' else node
        return self.power()

    def power(self):
        base = self.postfix()
        if self.peek() == ('op', '^'):
            self.take()
            return ('pow', base, self.unary())
        return base

    def postfix(self):
        node = self.atom()
        while self.peek() == ('op', '%'):
            self.take()
            node = ('div', node, ('num', Fraction(100)))
        return node

    def atom(self):
        kind, val = self.take()
        if kind in ('num', 'id'):
            return (kind, val)
        if kind == 'fn':
            self.take('(')
            args = [self.expr()]
            while self.peek() == ('op', ';'):
                self.take()
                args.append(self.expr())
            self.take(')')
            if len(args) != 1 and val not in ('min', 'max', 'diff'):
                raise CalcError('У функции %s один аргумент.' % val)
            return ('fn', val, args)
        if val == '√':
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise CalcError('Слишком глубокие скобки.')
            node = ('root', self.atom())
            self.depth -= 1
            return node
        if val == '(':
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise CalcError('Слишком глубокие скобки.')
            node = self.expr()
            self.take(')')
            self.depth -= 1
            return node
        raise CalcError('Ожидалось число.')


def parse(text):
    return _Parser(_tokens(_norm(text))).parse()


# Многочлен от одной переменной: (имя или None, {степень: коэффициент}).

def _poly(c, var=None):
    return var, {k: v for k, v in c.items() if v != 0}


def _join(a, b):
    if a[0] and b[0] and a[0] != b[0]:
        raise CalcError('Больше одной неизвестной.')
    return a[0] or b[0]


def _bounded(p):
    for v in p[1].values():
        _check(v)
    if p[1] and max(p[1]) > MAX_POWER:
        raise CalcError('Степень больше 10.')
    return p


def _const(p):
    if any(k for k in p[1]):
        return None
    return p[1].get(0, Fraction(0))


def evaluate_poly(node, env=None):
    """Дерево → многочлен от одной переменной; env подставляет известные значения."""
    env = env or {}
    kind = node[0]
    if kind == 'num':
        return _poly({0: node[1]})
    if kind == 'id':
        if node[1] in env:
            return _poly({0: env[node[1]]})
        return _poly({1: Fraction(1)}, node[1])
    if kind == 'neg':
        p = evaluate_poly(node[1], env)
        return _poly({k: -v for k, v in p[1].items()}, p[0])
    if kind == 'root':
        value = _const(evaluate_poly(node[1], env))
        if value is None:
            raise CalcError('Корень из неизвестной не поддерживаю.')
        exact = _sqrt(value) if value >= 0 else None
        if exact is None:
            raise CalcError('Точного корня нет.')
        return _poly({0: exact})
    a = evaluate_poly(node[1], env)
    b = evaluate_poly(node[2], env)
    var = _join(a, b)
    if kind in ('add', 'sub'):
        sign = 1 if kind == 'add' else -1
        c = dict(a[1])
        for k, v in b[1].items():
            c[k] = c.get(k, 0) + sign * v
        return _bounded(_poly(c, var))
    if kind == 'mul':
        c = {}
        for ka, va in a[1].items():
            for kb, vb in b[1].items():
                if ka + kb > MAX_POWER:
                    raise CalcError('Степень больше 10.')
                c[ka + kb] = c.get(ka + kb, 0) + va * vb
        return _bounded(_poly(c, var))
    if kind == 'div':
        d = _const(b)
        if d is None:
            raise CalcError('Деление на неизвестную не поддерживаю.')
        if d == 0:
            raise CalcError('Деление на ноль.')
        return _bounded(_poly({k: v / d for k, v in a[1].items()}, a[0]))
    if kind == 'pow':
        n = _const(b)
        if n is None or n.denominator != 1 or abs(n) > MAX_POWER:
            raise CalcError('Степень только целая, по модулю до 10.')
        n = int(n)
        base = _const(a)
        if base is not None:
            if base == 0 and n < 0:
                raise CalcError('Деление на ноль.')
            if abs(base.numerator) > MAX_ABS or base.denominator > MAX_ABS:
                raise CalcError('Число вне границ.')
            return _bounded(_poly({0: base ** n}))
        if n < 0:
            raise CalcError('Отрицательная степень неизвестной не поддерживается.')
        out = (None, {0: Fraction(1)})
        for _ in range(n):
            c = {}
            for ka, va in out[1].items():
                for kb, vb in a[1].items():
                    if ka + kb > MAX_POWER:
                        raise CalcError('Степень больше 10.')
                    c[ka + kb] = c.get(ka + kb, 0) + va * vb
            out = _bounded(_poly(c, a[0]))
        return out
    raise CalcError('Неизвестная операция.')


def evaluate(text, env=None):
    """Значение выражения без неизвестных, Fraction. Иначе CalcError."""
    value = _const(evaluate_poly(parse(text), env))
    if value is None:
        raise CalcError('В выражении есть неизвестная.')
    return value


def check_equality(text):
    """«a = b» без неизвестных → {'left', 'right', 'left_value', 'right_value', 'ok'}."""
    parts = _norm(text).split('=')
    if len(parts) != 2:
        raise CalcError('Нужно ровно одно «=».')
    left, right = evaluate(parts[0]), evaluate(parts[1])
    return {'left': parts[0].strip(), 'right': parts[1].strip(), 'left_value': left,
            'right_value': right, 'ok': left == right}


def _sqrt(q):
    """Точный корень дроби или None."""
    n, d = math.isqrt(q.numerator), math.isqrt(q.denominator)
    return Fraction(n, d) if n * n == q.numerator and d * d == q.denominator else None


def solve(text):
    """Линейное или квадратное уравнение от одной переменной.

    → {'var', 'roots': [Fraction | float], 'exact': bool, 'kind'}; kind: 'linear',
    'quadratic', 'none' (корней нет), 'any' (верно при любом значении).
    """
    parts = _norm(text).split('=')
    if len(parts) != 2:
        raise CalcError('Нужно ровно одно «=».')
    a, b = evaluate_poly(parse(parts[0])), evaluate_poly(parse(parts[1]))
    var = _join(a, b)
    c = dict(a[1])
    for k, v in b[1].items():
        c[k] = c.get(k, 0) - v
    c = {k: v for k, v in c.items() if v != 0}
    deg = max(c) if c else 0
    if deg > 2:
        raise CalcError('Степень выше второй не решаю.')
    if deg == 0:
        return {'var': var, 'roots': [], 'exact': True, 'kind': 'none' if c else 'any'}
    if deg == 1:
        return {'var': var, 'roots': [-c.get(0, 0) / c[1]], 'exact': True, 'kind': 'linear'}
    qa, qb, qc = c[2], c.get(1, Fraction(0)), c.get(0, Fraction(0))
    disc = qb * qb - 4 * qa * qc
    if disc < 0:
        return {'var': var, 'roots': [], 'exact': True, 'kind': 'none'}
    root = _sqrt(disc)
    if root is not None:
        roots = sorted({(-qb - root) / (2 * qa), (-qb + root) / (2 * qa)})
        return {'var': var, 'roots': roots, 'exact': True, 'kind': 'quadratic'}
    r = math.sqrt(disc)
    roots = sorted({float((-qb - Fraction(r)) / (2 * qa)), float((-qb + Fraction(r)) / (2 * qa))})
    return {'var': var, 'roots': roots, 'exact': False, 'kind': 'quadratic'}


def fmt(value):
    """Fraction → строка: целое, конечная десятичная через запятую или a/b."""
    if isinstance(value, float):
        return ('≈%.4f' % value).rstrip('0').rstrip('.').replace('.', ',')
    if value.denominator == 1:
        return str(value.numerator)
    d = value.denominator
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    if d == 1:
        text = '%.12f' % (value.numerator / value.denominator)
        return text.rstrip('0').rstrip('.').replace('.', ',')
    return '%d/%d' % (value.numerator, value.denominator)


# ─── Факты для модели из записи ученика ──────────────────────────────────

#: Куски, между которыми равенства не связаны: строки, «;», «, », следствия.
_SPLIT = re.compile(r'[;\n]|,\s|=>|⇒|→|->|\bзначит\b|\bтогда\b|\bследовательно\b|\bоткуда\b',
                    re.I)
#: Кусок, похожий на математическую запись (латинские буквы, цифры, знаки).
_MATHY = re.compile(r'[0-9A-Za-z_()√+\-−–*/×·⋅:÷^%.,=\s₀-₉²³]+')
_PLAIN = re.compile(r'\s*-?\d+(?:[.,]\d+)?\s*$')
_NAME = re.compile(r'\s*[A-Za-z](?:_?[A-Za-z0-9]){0,3}\s*$')


def _chains(text):
    """Цепочки «a = b = c» из текста ученика, каждая списком частей."""
    out = []
    # «Проверь: 120/4 = 40», «Ответ:42» — двоеточие после слова или перед пробелом
    # разделяет, а «120:4» между числами остаётся делением.
    text = re.sub(r':(?=\s)|(?<=[^\W\d_]):', ';', str(text or ''))
    for seg in _SPLIT.split(_norm(text)):
        for piece in _MATHY.findall(seg):
            piece = piece.strip(' ,.').lstrip('*/^%').strip()
            if '=' in piece and len(piece) <= MAX_LEN and re.search(r'\d|[A-Za-z]', piece):
                parts = [p.strip() for p in piece.split('=')]
                if all(parts):
                    out.append(parts)
    return out


#: «TC(0)», «P(5)», «f(x)»: значение функции. Умножением его не читаем.
_CALLED = re.compile(r'[A-Za-z]\w{0,3}\(\s*(?:-?\d+(?:[.,]\d+)?|[A-Za-z]\d?)\s*\)')


def _try(text, env=None):
    if _CALLED.search(_norm(text)):
        return None
    try:
        return evaluate_poly(parse(text), env)
    except (CalcError, ZeroDivisionError, OverflowError, RecursionError):
        return None


def facts(text, hide=False):
    """Проверенные сервером равенства из записи ученика, строки для модели.

    Считаем только то, что ученик написал: числовые равенства и равенства с его
    же значениями неизвестных («P = 30»). Уравнение сами не решаем: корень был бы
    ответом, которого ученик не писал. `hide`: ученик просил без ответа, верных чисел не пишем.
    """
    chains = _chains(text)
    known, clash = {}, set()
    for parts in chains:
        for i, part in enumerate(parts):
            if not _NAME.match(part):
                continue
            for other in parts[:i] + parts[i + 1:]:
                val = _try(other)
                value = _const(val) if val else None
                if value is None:
                    continue
                name = part.strip()
                if name in known and known[name] != value:
                    clash.add(name)
                known.setdefault(name, value)
    env = {k: v for k, v in known.items() if k not in clash}
    out, seen = [], set()
    for parts in chains:
        for left, right in zip(parts, parts[1:]):
            if _PLAIN.match(left) and _PLAIN.match(right):
                continue  # «30 = 30»: проверять нечего
            a, b = _try(left), _try(right)
            used = ''
            if a is None or b is None:
                continue
            if (_NAME.match(left) and _const(b) is not None) or (
                    _NAME.match(right) and _const(a) is not None):
                continue  # «P = 30», «Q = 100 - 60»: определение значения, а не вычисление
            if _const(a) is None or _const(b) is None:
                names = {n for n in (a[0], b[0]) if n}
                if not names or any(n not in env for n in names):
                    continue
                a, b = _try(left, env), _try(right, env)
                if a is None or b is None or _const(a) is None or _const(b) is None:
                    continue
                used = 'при ' + ', '.join('%s = %s' % (n, fmt(env[n])) for n in sorted(names)) + ' '
            lv, rv = _const(a), _const(b)
            key = (left, right, used)
            if key in seen:
                continue
            seen.add(key)
            shown = '%s = %s' % (left, right)
            if lv == rv:
                out.append('сервер проверил: %s%s%s верно'
                           % (used, 'равенство ' if used else '', shown))
            elif hide:
                out.append('сервер проверил: %s%s не равно %s' % (used, left, right))
            elif used:
                out.append('сервер проверил: %sравенство %s неверно: слева %s, справа %s'
                           % (used, shown, fmt(lv), fmt(rv)))
            elif _PLAIN.match(right) or _PLAIN.match(left):
                expr, claimed, real = (left, right, lv) if _PLAIN.match(right) else (right, left, rv)
                out.append('сервер проверил: неверно: %s = %s, а не %s' % (expr, fmt(real), claimed))
            else:
                out.append('сервер проверил: неверно: %s = %s, а %s = %s'
                           % (left, fmt(lv), right, fmt(rv)))
            if len(out) >= MAX_FACTS:
                return out
    return out


# ─── Арифметика самого помощника ─────────────────────────────────────────

_FORMULA = re.compile(r'\$\$([^$]+)\$\$|\$([^$\n]+)\$')
#: Единица после счёта: «160·840 = 134,4 тыс. руб.», «0,2·0,5 = 10 процентов». Итог сверяем и как есть, и с множителем.
_SCALE = re.compile(r'[ \t]*(?:тыс|млн|млрд|миллион|миллиард|трлн|процент)')
_SCALES = ('/1000', '/1000000', '/1000000000', '*100', '*1000')
#: «1 млн 280 тыс.»: итог записан двумя числами.
_TWO_SCALES = re.compile(r'[ \t]*[а-я]+\.?[ \t]*\$?\d')
#: «При Q = 10: 24*2 = 48» и «20000 : 5 x 3 = 12000»: двоеточие бывает и знаком, и делением.
_COLON = re.compile(r'(\d+(?:[.,]\d+)?)[ \t]*:[ \t]*$')
#: «750{,}000», «10.800»: в чужой записи это и дробь, и тысячи.
DOTTED = re.compile(r'(?<![\d.,])[1-9]\d{0,2}(?:(?:\.\d{3})+|(?:(?:,|\{,\})\d{3})+)(?![\d.,])')


def _tidy(text):
    """Одна запись вместо многих: \\( … \\) как доллары, «15 \\ 300» и «1 279 422» слитно, «\\*», «⁄» и «х» между числами знаками."""
    text = re.sub(r'(?<!\\)\\\$', ' ', str(text or '')).replace('\\*', '*').replace('⁄', '/').replace('\u202f', ' ').replace('\u00a0', ' ')
    text = re.sub(r'(?<!\\)\\[()]', '$', re.sub(r'(?<!\\)\\[\[\]]', '$$$$', text)).replace('{,}', ',')
    text = re.sub(r'(?<=\d)\s*(?:\\[,;:! ]|\{\s\}|~)\s*(?=\d{3}(?!\d))', '', text)
    text = re.sub(r'(?<![\d.,])\d{1,4}(?: \d{3})+(?!\d)', lambda m: m.group(0).replace(' ', ''), text)
    return re.sub(r'(?<=\d)\s*[хХxX]\s*(?=\d)', '*', text)
_STEP = re.compile(r'\\(?:quad|qquad|Rightarrow|Longrightarrow|implies|iff|to|\\)(?![A-Za-z])|;|,\s|&|\n')
_NOT_EQUAL = re.compile(r'[<>≈≠≤≥~!|]|\\(?:approx|ne|neq|le|leq|ge|geq|lt|gt|sim|in|text)(?![A-Za-z])|\d\s*\\[dt]?frac|\d\s+\d')


def slips(text):
    """Неверные числовые равенства в формулах текста: [(левая часть, что написано, сколько на самом деле)].

    Смотрим только формулы в долларах и только соседние части цепочки, где обе стороны числа. Округление
    ошибкой не считаем, записи с буквами, словами и знаком «≈» пропускаем.
    """
    text, out = _tidy(text), []
    for m in _FORMULA.finditer(text):
        steps = _STEP.split(m.group(1) or m.group(2))
        before, after = text[:m.start()].rstrip(), text[m.end():]
        for i, step in enumerate(steps):
            if '=' not in step or _NOT_EQUAL.search(step):
                continue
            parts = [p.strip(' .:') for p in step.split('=')]
            # Счёт начат или закончен за долларами: «75 + 124 – $146 = 53$», «$160·840 = 134,4$ тыс.», «НДФЛ $2024 = 5·0,13$».
            if i == 0 and (_AFTER_SIGN.search(before) or re.match(r'[+*/]|\\(?:cdot|times)', parts[0]) or (
                    re.search(r'[А-Яа-яЁё]$', before) and _PLAIN.match(parts[0]))):
                parts = parts[1:]
            last = i == len(steps) - 1
            if last and (_MORE.match(after) or _SCALE.match(after) and _TWO_SCALES.match(after)):
                parts = parts[:-1]
            out += _judge(parts, last and _SCALE.match(after), i == 0 and _COLON.search(before))
    return out


#: Слева от куска счёт уже идёт: «Ц*», «1000 облигаций * (», «2%*», «200 — ». Жирный шрифт ** сюда не относится.
_AFTER_SIGN = re.compile(r'(?:[+−–×·∙⋅/^√_]|[\d)%$][ \t]*[-—]|[\w)%$][ \t]*(?<!\*)\*)[ \t]*$')
#: Справа счёт продолжается. «$24*2 = 50$ *Ответ*» это курсив, а не умножение.
_MORE = re.compile(r'[ \t]*(?:[+×·∙⋅/^%]|[-−–][ \t]*[\d(])|(?:[ \t]*\*[ \t]+|\*)[\d(A-Za-zА-Яа-яЁё]')


def _judge(parts, scaled=False, colon=None):
    """Ошибка, только если не сходится ни одно честное чтение: «10.800» и «750,000» бывают тысячами, « : » бывает
    двоеточием, а «134,4 тыс.» это 134 400."""
    wrong = _wrong(parts)
    if not wrong:
        return []
    other = [[DOTTED.sub(lambda m: re.sub(r'[.,]', '', m.group(0)), p) for p in parts], [p.rsplit(' : ', 1)[-1] for p in parts]]
    if colon and parts:
        other.append(['%s/%s' % (colon.group(1), parts[0])] + parts[1:])
    if scaled and len(parts) > 1 and len(wrong) == 1:
        other += [['(%s)%s' % (parts[-2], x), parts[-1]] for x in _SCALES if wrong[0][:2] == (parts[-2], parts[-1])]
    return wrong if all(x == parts or _wrong(x) for x in other) else []


def _wrong(parts):
    """Соседние части цепочки равенств, где обе стороны числа и они не равны."""
    out = []
    for left, right in zip(parts, parts[1:]):
        if re.search(r'[A-Za-z]', _norm(left) + _norm(right)):
            continue        # «TC(0) = 36» это значение функции, а не TC·0
        a, b = _try(left), _try(right)
        a, b = a and _const(a), b and _const(b)
        if a is None or b is None or _rounded(a, right, b) or _rounded(b, left, a) or abs(a - b) <= _blur(left, a) + _blur(right, b):
            continue
        out.append((left, right, fmt(a)))
    return out


def _blur(written, value):
    """На сколько могли увести округлённые числа внутри счёта: «2,333/(−0,747)». Ставку 0,13 и множитель 1,05
    считаем точными, приближёнными только 1/3, 1/6 и дроби от трёх знаков, и не больше двух процентов итога."""
    written, out = _norm(written), Fraction(0)
    for m in re.finditer(r'\d+[.,](\d{3,}|[36]3|[16]7|66|83)(?!\d)', written):
        near = Fraction(m.group(0).replace(',', '.')) + Fraction(1, 2 * 10 ** len(m.group(1)))
        moved = _try('%s(%d/%d)%s' % (written[:m.start()], near.numerator, near.denominator, written[m.end():]))
        moved = moved and _const(moved)
        out += abs(moved - value) if moved is not None else 0
    return max(min(out * Fraction(51, 50), abs(value) / 50), _rough_sum(written))


def _rough_sum(written):
    """Сумма округлённых слагаемых: «−100 + 54,55 + 49,59 = 4,13» верно, хотя по записанным числам 4,14."""
    if not re.fullmatch(r'[\s+\-−–]*\d+(?:[.,]\d+)?(?:\s*[+\-−–]\s*\d+(?:[.,]\d+)?)+\s*', written):
        return Fraction(0)
    tails = re.findall(r'\d[.,](\d{2,})(?!\d)', written)
    return sum(Fraction(1, 2 * 10 ** len(t)) for t in tails) if len(tails) > 1 else Fraction(0)


_COUNT = r'[-−]?[(\d][\d ()+\-−–*×·∙⋅/.,]*'
#: Счёт обычным текстом: «Q = 50 - 24 = 30». Слева должно быть действие, иначе «1 = 2» из нумерации.
_CHAIN = re.compile(r'%s(?:=\s*%s)+' % (_COUNT, _COUNT))


def plain_slips(text):
    """То же, что `slips`, но для счёта вне долларов. Кусок большего выражения («P - 5 - 3 = 2») и числа с множителем
    («15 000 × 2 = 30 тыс.») не судим."""
    text, out = _FORMULA.sub('$', _tidy(text)), []
    for m in _CHAIN.finditer(text):
        said = m.group(0).rstrip(' .,:')
        before, after = text[:m.start()], text[m.start() + len(said):]
        parts = [p.strip(' .,:*').replace('–', '-') for p in said.split('=')]
        # Крайняя часть приклеена к букве или знаку: она обрывок, а середина цепочки цела.
        if re.search(r'(?:[A-Za-z\d)+\-−–×·∙/^√%$][ \t]*|[А-Яа-яЁё.,_])$', before.rstrip(' *') if before.endswith('**') else before) or _AFTER_SIGN.search(before):
            parts = parts[1:]
        if re.match(r'[ \t*]*[A-Za-z\d(^%√²³$]', after) or _MORE.match(after) or _SCALE.match(after) and _TWO_SCALES.match(after):
            parts = parts[:-1]
        # Одно число в начале это номер или аргумент: «Прибыль фирмы 1 = 50·20 − 400», «Q(9) = 40 − 36», «2025 = 0,3 + 0,4».
        if parts and re.fullmatch(r'[-−(]*\d+(?:[.,]\d+)?\)*', parts[0]):
            parts = parts[1:]
        if any(re.search(r'\d\s*[+\-−–*×·∙⋅/]', p) for p in parts) and not any(re.search(r'\d\s+\d|,\s', p) for p in parts):
            out += _judge(parts, _SCALE.match(after), _COLON.search(before))
    return out


def _rounded(real, written, value):
    """Записанное число совпадает с настоящим или честно округляет его."""
    if real == value:
        return True
    shown = _norm(written).replace(' ', '')
    m = re.fullmatch(r'-?\d+(?:[.,](\d+))?(%?)', shown)
    if not m:
        return False
    unit = Fraction(1, 10 ** len(m.group(1) or '')) / (100 if m.group(2) else 1)
    # Целое вместо дроби это округление только у чисел побольше: «10/3 = 3» остаётся ошибкой.
    return abs(real - value) <= unit * Fraction(51, 100) and (bool(m.group(1)) or abs(value) >= 10)
