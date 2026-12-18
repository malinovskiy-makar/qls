# -*- coding: utf-8 -*-
"""«Фудкорт»: движок игры на сервере.

Точная копия движка в браузере (`play/static/play/foodcourt.js`): тот же
генератор случайности mulberry32, тот же порядок вызовов. Браузер нужен
для анимации, а прибыль для таблицы считает только сервер — по решениям
игрока, а не по числу, которое прислал клиент.

⚠️ Любая правка правил — это новая ENGINE_VERSION и правка в ОБОИХ файлах
сразу; согласованность сторожит `play/tests/test_foodcourt.py`
(эталонные фестивали, посчитанные браузерным движком).
"""
import math
from datetime import date

ENGINE_VERSION = 1
ROUNDS = 3
LOCS = ('Главная сцена', 'Аттракционы')
P_MIN, P_MAX = 1, 12
Q_MIN, Q_MAX = 0, 15
# День первого фестиваля дня: номер фестиваля дня = 1000 + дни от него.
DAILY_EPOCH = date(2026, 12, 1)
MASK = 0xFFFFFFFF

EVENTS = (
    {'k': 'rain', 't': 'Начался дождь', 'd': 'Почти все у аттракционов ушли под навес к сцене.'},
    {'k': 'meat', 't': 'Подорожало мясо', 'd': 'Себестоимость бургера +2.'},
    {'k': 'bus', 't': 'Приехал автобус школьников',
     'd': '12 человек с бюджетом 5 первыми идут к аттракционам.'},
    {'k': 'tax', 't': 'Налог с продаж',
     'd': 'С каждого проданного бургера 1 монета уходит в бюджет города.'},
    {'k': 'vip', 't': 'VIP-гости', 'd': '6 человек с бюджетом 10 последними приходят к сцене.'},
)
BOT_NAMES = ('Бургер Бро', 'Гриль Сити')


def _imul(a, b):
    return (a * b) & MASK


def rng(seed):
    """mulberry32 побитно как в JS: все операции по модулю 2**32."""
    state = [seed & MASK]

    def nxt():
        s = (state[0] + 0x6D2B79F5) & MASK
        state[0] = s
        t = _imul(s ^ (s >> 15), 1 | s)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) & MASK) ^ t
        return ((t ^ (t >> 14)) & MASK) / 4294967296
    return nxt


def ri(r, a, b):
    return a + math.floor(r() * (b - a + 1))


def shuffle(r, a):
    for i in range(len(a) - 1, 0, -1):
        j = math.floor(r() * (i + 1))
        a[i], a[j] = a[j], a[i]
    return a


def js_round(x):
    """Math.round из JS: половина — вверх, а не к чётному, как round()."""
    return math.floor(x + 0.5)


def crowd(r, n):
    levels = shuffle(r, [4, 5, 6, 7, 8, 9, 10])[:3]
    left, groups = n, []
    for i, b in enumerate(levels):
        c = left if i == 2 else ri(r, 3, max(3, left - 3 * (2 - i) - 3))
        left -= c
        groups.append([b] * c)
    out = []
    for g in shuffle(r, groups):
        out.extend(g)
    return out


def scenario(seed):
    r = rng(seed * 7919 + 13)
    evs = shuffle(r, list(EVENTS))[:2]
    rounds = []
    for i in range(ROUNDS):
        cost, tax = 3, 0
        stage = crowd(r, ri(r, 16, 22))
        attr = crowd(r, ri(r, 8, 14))
        ev = evs[i - 1] if i else None
        k = ev['k'] if ev else ''
        if k == 'rain':
            m = math.ceil(len(attr) * 0.7)
            stage, attr = stage + attr[:m], attr[m:]
        if k == 'meat':
            cost = 5
        if k == 'bus':
            attr = [5] * 12 + attr
        if k == 'tax':
            tax = 1
        if k == 'vip':
            stage = stage + [10] * 6
        rounds.append({'cost': cost, 'tax': tax, 'ev': ev, 'buyers': [stage, attr]})
    styles = shuffle(r, ['dump', 'prem', 'nich', 'mid'])[:2]
    bots = [{'id': 'b%d' % i, 's': s, 'name': BOT_NAMES[i]} for i, s in enumerate(styles)]
    return {'seed': seed, 'rounds': rounds, 'bots': bots}


def demand(bs, p):
    return sum(1 for b in bs if b >= p)


def mono_price(bs, c):
    best, v = c + 1, -1
    for p in range(c + 1, 12):
        x = (p - c) * demand(bs, p)
        if x > v:
            v, best = x, p
    return best


def bot_move(bot, rd, seed, round_index):
    r = rng(seed * 31 + round_index * 101 + ord(bot['id'][1]))
    big = 0 if len(rd['buyers'][0]) >= len(rd['buyers'][1]) else 1
    c = rd['cost'] + rd['tax']
    loc, s = big, bot['s']
    if s == 'dump':
        p = c + 1 + ri(r, 0, 1)
        q = min(15, js_round(demand(rd['buyers'][loc], p) * 0.75))
    elif s == 'prem':
        p = min(10, mono_price(rd['buyers'][loc], c) + 1)
        q = max(2, demand(rd['buyers'][loc], p))
    elif s == 'nich':
        loc = 1 - big
        p = mono_price(rd['buyers'][loc], c)
        q = demand(rd['buyers'][loc], p)
    else:  # mid
        p = max(c + 1, mono_price(rd['buyers'][loc], c) - 1)
        q = min(15, js_round(demand(rd['buyers'][loc], p) * 0.6))
    return {'id': bot['id'], 'loc': loc, 'p': p, 'q': max(0, min(15, q))}


def sell(rd, moves):
    """Покупатели по очереди идут к самому дешёвому фудтраку по карману,
    у которого остался запас; при равной цене — к тому, кто продал меньше
    (при равенстве и тут — к стоящему раньше в списке, как в JS)."""
    st = {m['id']: {'sold': 0, 'left': m['q']} for m in moves}
    log = [[], []]
    for loc in (0, 1):
        here = [m for m in moves if m['loc'] == loc]
        for b in rd['buyers'][loc]:
            ok = [m for m in here if st[m['id']]['left'] > 0 and m['p'] <= b]
            if not ok:
                log[loc].append(None)
                continue
            min_p = min(m['p'] for m in ok)
            pick = sorted([m for m in ok if m['p'] == min_p],
                          key=lambda m: st[m['id']]['sold'])[0]
            st[pick['id']]['sold'] += 1
            st[pick['id']]['left'] -= 1
            log[loc].append(pick['id'])
    res = {}
    for m in moves:
        sold = st[m['id']]['sold']
        res[m['id']] = dict(m, sold=sold,
                            profit=sold * (m['p'] - rd['tax']) - rd['cost'] * m['q'])
    return res, log


def valid_decisions(raw):
    """Решения игрока из запроса: ровно три хода в допустимых границах.
    Возвращает чистый список или None."""
    if not isinstance(raw, list) or len(raw) != ROUNDS:
        return None
    out = []
    for d in raw:
        if not isinstance(d, dict):
            return None
        try:
            loc, p, q = int(d.get('loc')), int(d.get('p')), int(d.get('q'))
        except (TypeError, ValueError):
            return None
        if loc not in (0, 1) or not P_MIN <= p <= P_MAX or not Q_MIN <= q <= Q_MAX:
            return None
        out.append({'loc': loc, 'p': p, 'q': q})
    return out


def play(seed, decisions):
    """Пересчитать фестиваль: прибыль игрока и соперников по раундам."""
    g = scenario(seed)
    rounds, totals = [], {'me': 0}
    for b in g['bots']:
        totals[b['id']] = 0
    for i, rd in enumerate(g['rounds']):
        bots = [bot_move(b, rd, seed, i) for b in g['bots']]
        res, _ = sell(rd, [dict(decisions[i], id='me')] + bots)
        for k, v in res.items():
            totals[k] += v['profit']
        rounds.append(res)
    return {'total': totals['me'], 'totals': totals, 'rounds': rounds,
            'bots': g['bots']}


def daily_seed(today=None):
    today = today or date.today()
    return 1000 + (today - DAILY_EPOCH).days
