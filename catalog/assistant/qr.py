"""QR-код короткого адреса картинкой SVG, без сторонней библиотеки (22.12.2026).

Байтовый режим, уровень коррекции M, версии 1–6: до 106 знаков, ссылке съёмки этого хватает.
Устройство по ISO/IEC 18004. Проверка обратным чтением — `catalog/tests/test_assistant_qr.py`.
"""
#: Версия → (кодовых слов коррекции на блок, блоков, слов данных в блоке). Блоки одинаковые.
_LEVEL_M = {1: (10, 1, 16), 2: (16, 1, 28), 3: (26, 1, 44), 4: (18, 2, 32), 5: (24, 2, 43), 6: (16, 4, 27)}
_MASKS = (lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
          lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
          lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
          lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0)

_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i], _LOG[_x] = _x, _i
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return _EXP[_LOG[a] + _LOG[b]] if a and b else 0


def _check_words(data, n):
    """Кодовые слова Рида — Соломона: остаток от деления на порождающий многочлен."""
    gen = [1]
    for i in range(n):
        gen = [a ^ _mul(b, _EXP[i]) for a, b in zip(gen + [0], [0] + gen)]
    rest = list(data) + [0] * n
    for i in range(len(data)):
        lead = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= _mul(g, lead)
    return rest[-n:]


def _words(raw):
    version = next((v for v, (_, blocks, size) in _LEVEL_M.items() if len(raw) <= blocks * size - 2), None)
    if version is None:
        raise ValueError('Адрес длиннее 106 знаков.')
    n, blocks, size = _LEVEL_M[version]
    bits = '0100' + format(len(raw), '08b') + ''.join(format(b, '08b') for b in raw) + '0000'
    words = [int(bits[i:i + 8].ljust(8, '0'), 2) for i in range(0, len(bits), 8)][:blocks * size]
    words += [(0xEC, 0x11)[i % 2] for i in range(blocks * size - len(words))]
    parts = [words[i * size:(i + 1) * size] for i in range(blocks)]
    checks = [_check_words(p, n) for p in parts]
    return version, [w for col in zip(*parts) for w in col] + [w for col in zip(*checks) for w in col]


def _blank(version):
    """Поле со служебными узорами; None — место данных."""
    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < size and 0 <= left + c < size:
                    ring = max(abs(r - 3), abs(c - 3))
                    grid[top + r][left + c] = ring in (0, 1, 3)
    if version > 1:
        mid = size - 7
        for r in range(-2, 3):
            for c in range(-2, 3):
                grid[mid + r][mid + c] = max(abs(r), abs(c)) != 1
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = i % 2 == 0
    for r, c in _format_cells(size):
        grid[r][c] = False
    grid[size - 8][8] = True
    return grid


def _format_cells(size):
    """Две копии сведений о формате: по 15 клеток, от старшего бита к младшему."""
    first = [(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)] + [(r, 8) for r in (7, 5, 4, 3, 2, 1, 0)]
    second = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
    return first + second


def _path(size):
    """Клетки в порядке заполнения: парами столбцов справа налево, змейкой."""
    up = True
    for right in [c for c in range(size - 1, 0, -2) if c > 6] + [5, 3, 1]:
        for r in (range(size - 1, -1, -1) if up else range(size)):
            yield r, right
            yield r, right - 1
        up = not up


def _penalty(grid):
    size, total = len(grid), 0
    lines = [''.join('1' if x else '0' for x in row) for row in grid]
    lines += [''.join('1' if row[c] else '0' for row in grid) for c in range(size)]
    for line in lines:
        run = 1
        for a, b in zip(line, line[1:] + '#'):
            if a == b:
                run += 1
            else:
                total += run - 2 if run >= 5 else 0
                run = 1
        total += 40 * sum(line.startswith(p, i) for p in ('10111010000', '00001011101') for i in range(size - 10))
    total += 3 * sum(grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]
                     for r in range(size - 1) for c in range(size - 1))
    dark = sum(map(sum, grid)) * 100 / size ** 2
    return total + 10 * int(abs(dark - 50) / 5)


def matrix(text):
    """Адрес → квадрат из True (тёмная клетка) и False."""
    version, words = _words(text.encode('utf-8'))
    base = _blank(version)
    size = len(base)
    bits = ''.join(format(w, '08b') for w in words)
    cells = [(r, c) for r, c in _path(size) if base[r][c] is None]
    best = None
    for number, mask in enumerate(_MASKS):
        grid = [row[:] for row in base]
        for i, (r, c) in enumerate(cells):
            grid[r][c] = (i < len(bits) and bits[i] == '1') != mask(r, c)
        rest = number << 10          # уровень M — биты 00
        for shift in range(4, -1, -1):
            rest ^= 0x537 << shift if rest >> (shift + 10) & 1 else 0
        info = (number << 10 | rest) ^ 0x5412
        for i, (r, c) in enumerate(_format_cells(size)):
            grid[r][c] = bool(info >> (14 - i % 15) & 1)
        score = _penalty(grid)
        if best is None or score < best[0]:
            best = score, grid
    return best[1]


def svg(text):
    """Картинка с полями в четыре клетки. Цвета не из темы: сканеру нужен тёмный код на светлом."""
    grid = matrix(text)
    side = len(grid) + 8
    path = ''.join('M%d %dh1v1h-1z' % (c + 4, r + 4) for r, row in enumerate(grid) for c, x in enumerate(row) if x)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" shape-rendering="crispEdges">'
            '<path fill="#fff" d="M0 0h%dv%dH0z"/><path fill="#000" d="%s"/></svg>' % (side, side, side, side, path))
