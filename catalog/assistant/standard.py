"""Типовые задачи, которые сервер решает до модели: монополия с одним рынком, рынок с потоварным налогом (27.12.2026).

Живые прогоны: на «P = 10 - Q/3, TC = min(…)» модель шесть раз звала счёт и потеряла второй оптимум, на налоге
ошиблась в сложении. Здесь ответ точный, стоит миллисекунды и убирает круги счёта. Условие читаем только из слов
ученика и только простое: есть второй рынок, квота, мощность или другое усложнение, значит, молчим.
"""
import re

from . import algebra, calc

#: Рядом с такими словами задача уже не типовая.
_HARDER = re.compile(r'субсид|дотац|потол|квот|дискрим|мощност|групп|курно|штакельберг|лидер|бертран|картел|сговор|экспорт|импорт|миров|'
                     r'пошлин|реклам|минимальн|максимальн\w+ цен|не (?:больше|более|меньше|менее|выше|ниже)|'
                     r'\bдв(?:а|е|ух|ум)\b|\bтри\b|трёх|втор(?:ой|ая|ую|ом) (?:рын|фирм|завод|групп|период)|завод|период|выручк\w+ максим|'
                     r'закуп|гарантир|регулир|тариф|лиценз|роялти|штраф|сверх|монополистическ|аукцион|благотвор|'
                     r'максимиз\w+ (?:выручк|продаж|выпуск|объ)|монопсон|целы[ехй]|штук целиком|случайн|вероятн', re.I)
#: Ставку сменили или назвали сбор вместо ставки: число рядом со словом «налог» уже не ставка.
_TAX_MOVES = re.compile(r'(?:налог|акциз|ставк)\w*[^.;]{0,30}(?:увелич|повыс|сниз|уменьш|измен|вырос|удво)|(?:увелич|повыс|сниз|уменьш|измен|удво)\w*[^.;]{0,20}'
                        r'(?:налог|акциз|ставк)|собра|собир|(?:сбор|поступлени|доход)\w*[^.;]{0,40}\d', re.I)
_TAX = re.compile(r'(?:налог|акциз)\w*(?![^.;]*%)[^.;\d=]{0,40}?(?:\bt\s*=\s*)?(\d+(?:[.,]\d+)?)(?!\s*%|\d|\s*=)', re.I)
USE = ('Сервер решил это по числам из вопроса. Сначала убедись, что условие прочитано верно (given) и в нём нет ничего сверх него. '
       'Да: выводи решение сам по шагам, итог сверь с этим, calculate для этих чисел не нужен. Нет: не пользуйся.')


def ahead(text):
    """{'given', 'answer', 'use'} для типовой задачи или None."""
    text = str(text or '')
    if len(text) > 1500 or _HARDER.search(text):
        return None
    try:
        with algebra.budget(0.5):
            rows = algebra.written(text)
            out = _monopoly(rows) if re.search(r'монопол', text, re.I) and not re.search(r'налог|акциз', text, re.I) else _market(rows, text)
    except (calc.CalcError, ZeroDivisionError, OverflowError, RecursionError, KeyError, IndexError, ValueError, TypeError):
        return None
    return dict(out, use=USE) if out else None


def _pick(rows):
    """Строки условия по именам: {'P', 'TC', …: правая часть}. Одно имя дважды, значит, случаев несколько: None."""
    out = {}
    for row in rows:
        sides = row.split('=')
        if len(sides) != 2:
            return None
        node = algebra.parse(sides[0])
        if node[0] != 'id' or node[1] in out:
            return None
        out[node[1]] = sides[1].strip()
    return out


def _monopoly(rows):
    given = _pick(rows)
    if not given or not set(given) <= {'P', 'Q', 'Qd', 'Q_d', 'TC', 'MC', 'FC'} or len({'TC', 'MC'} & set(given)) != 1:
        return None
    demand = [(n, given[n]) for n in ('P', 'Q', 'Qd', 'Q_d') if n in given]
    if len(demand) != 1:
        return None
    name, right = demand[0]
    price = right if name == 'P' else algebra.show(algebra.solve(['Q = ' + right], ['P'])['solutions'][0]['P'])
    if algebra.names(algebra.parse(price)) != {'Q'}:
        return None
    cost = given.get('TC')
    if cost is None:
        cost = algebra.show(algebra.integral(given['MC'], 'Q', {}, None, None)) + ' + ' + given.get('FC', '0')
    elif 'FC' in given:
        return None
    if not algebra.names(algebra.parse(cost)) <= {'Q'}:
        return None
    ends = [s['Q'] for s in algebra.solve(['%s = 0' % price], ['Q'])['solutions']]
    ends = [x for x in ends if not isinstance(x, tuple) and x > 0]
    if len(ends) != 1:
        return None
    defs = {'P': algebra.parse(price), 'TC': algebra.parse(cost)}
    got = algebra.extremum('P*Q - TC', 'Q', defs, '0', algebra.show(ends[0]), False, False)
    if got['value'] is None or not got['at'] or len(got['at']) > 3:
        return None
    best = [{'Q': algebra.show(x), 'P': calc.fmt(algebra._tidy(algebra.number(defs['P'], {'Q': float(x)})))} for x in got['at']]
    answer = {'оптимум': best, 'прибыль': algebra.show(got['value'])}
    if len(best) > 1:
        answer['внимание'] = 'Прибыль в этих точках одинакова: оптимальных выпусков несколько, назови все.'
    if float(got['value']) < 0:
        answer['внимание'] = 'Прибыль отрицательна: сравни с закрытием, постоянные издержки могут быть невозвратными.'
    if 'TC' not in given and 'FC' not in given:
        answer['издержки'] = 'TC взяты как площадь под MC, постоянных нет: TC = %s' % algebra.show(algebra.exact(defs['TC']))
    return {'given': rows, 'answer': answer}


def _market(rows, text):
    given = _pick(rows)
    if not given:
        return None
    if re.search(r'налог|акциз', text, re.I):
        given = {n: x for n, x in given.items() if n not in ('t', 'T')}        # ставку читаем из слов
    demand = [given[n] for n in given if n in algebra._DEMAND]
    supply = [given[n] for n in given if n in algebra._SUPPLY]
    if len(demand) != 1 or len(supply) != 1 or len(given) != 2:
        return None
    if any(algebra.names(algebra.parse(x)) != {'P'} for x in demand + supply):
        return None
    taxes = _TAX.findall(text)
    if len(taxes) > 1 or (taxes and _TAX_MOVES.search(text)) or (not taxes and re.search(r'налог|акциз', text, re.I)):
        return None

    def at(tax):
        shifted = re.sub(r'(?<![A-Za-z])P(?![A-Za-z])', '(P - %s)' % tax, supply[0])
        points = []
        for s in algebra.solve(['%s = %s' % (demand[0], shifted)], ['P'])['solutions']:
            if isinstance(s['P'], tuple):
                return None
            q = algebra.number(algebra.parse(demand[0]), {'P': float(s['P'])})
            if q > 0 and s['P'] > 0:
                points.append((s['P'], algebra._tidy(q)))
        return points[0] if len(points) == 1 else None
    free = at('0')
    if free is None:
        return None
    answer = {'без налога' if taxes else 'равновесие': {'P': algebra.show(free[0]), 'Q': calc.fmt(free[1])}}
    if taxes:
        tax = calc.Fraction(taxes[0].replace(',', '.'))
        after = at(calc.fmt(tax))
        if after is None or after[0] <= tax:
            return None
        answer['с налогом %s за единицу' % calc.fmt(tax)] = {
            'цена покупателя': algebra.show(after[0]), 'цена продавца': algebra.show(after[0] - tax), 'Q': calc.fmt(after[1]),
            'сбор': calc.fmt(algebra._tidy(float(tax) * float(after[1])))}
        if all(algebra._diff(algebra._diff(algebra.exact(algebra.parse(x))[0], 'P'), 'P') == {} for x in demand + supply):
            answer['чистые потери'] = calc.fmt(algebra._tidy(float(tax) * (float(free[1]) - float(after[1])) / 2))
    return {'given': rows, 'answer': answer}
