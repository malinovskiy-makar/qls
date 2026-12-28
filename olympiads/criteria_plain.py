"""Критерии жюри обычным текстом → пункты с баллами (без кодов «K1»).

Жюри пишет по-разному: «Нахождение спроса — **2 балла**», «3 балла за вывод
КПВ», «+2 Вывод формулы», «Верный ответ (1 балл)». Точный разбор по кодам —
`ai_check.parse_criteria`; сюда приходит то, что он не взял.

⚠️ РАЗБОР ПРИНИМАЕТСЯ, ТОЛЬКО ЕСЛИ СОШЛИСЬ СУММЫ: всех пунктов — с максимумом
задания, пунктов каждой части — с объявленным «Всего за пункт — 4 балла».
Не сошлось — `None`, и проверка идёт по тексту критериев одним баллом.

⚠️ НИЧЕГО НЕ ТЕРЯЕТСЯ: строка, которая не стала пунктом (штраф, «Если…»,
примечание), уходит в правила жюри дословно. Текст в базе не меняется.
"""
import re

_NUM = r'(\d+(?:[.,]\d+)?)'
# Жирный и курсив, но не знак умножения «1,05*1,06».
_STARS = re.compile(r'\*{2,3}|__|(?<![\w\s)^{])\*|(?<!\^)(?<!\^\{)\*(?![\w\s(])|(?<!\S)\*(?=\w)|(?<=\w)\*(?!\S)')
_POINTS = re.compile(_NUM + r'\s*балл\w*', re.IGNORECASE)
_BULLET = re.compile(r'^(?:[-•–—]\s+|\(?\d{1,2}[.)]\s+)')
_PART = re.compile(r'^(?:пункт\s+)?\(?([а-яa-z])(?:\)|\s*[—–:-](?=\s*\d))\s*', re.IGNORECASE)
_K = re.compile(r'^([KК]\s?\d{1,3})\s*[.:)]?\s+', re.IGNORECASE)
# «… — 2 балла», «… → до 3 баллов», «… (1 балл)»; дальше — конец строки,
# «, из которых: …», «, причём …», скобка с пояснением или новое предложение.
_TAIL = re.compile(
    r'^(?P<text>.*?\S)\s*(?:(?:→|—|–|->|-|:)+\s*|\(\s*)(?:до\s+)?' + _NUM +
    r'\s*балл\w*\s*\)?(?P<rest>.*)$', re.IGNORECASE)
_HEAD = re.compile(
    r'^\+?\s*(?:до\s+)?' + _NUM + r'\s*балл\w*\s*(?:→|—|–|->|-|:)*\s*,?\s*(?P<text>(?:за|если)\s.*\S)$',
    re.IGNORECASE)
_PLUS = re.compile(r'^\+\s*' + _NUM + r'(?:\s*балл\w*)?\s*(?:→|—|–|->|-|:)*\s+(?P<text>\S.*)$',
                   re.IGNORECASE)
_OPENS = re.compile(r'^\s*[,(]?\s*(?:из\s+(?:них|которых)|прич[её]м|в\s+том\s+числе)|^\s*:\s*$',
                    re.IGNORECASE)
_REST_OK = re.compile(r'^\s*(?:$|[.;,]\s*$|[.;]\s+\S|\(|/)')
# Итог части или задания, а не пункт.
_TOTAL = re.compile(r'максимальн\w*|максимум|\bвсего\b|\bитого\b|минимальн\w*|не более|'
                    r'полный балл|\bсумм\w+ балл', re.IGNORECASE)
_PART_TOTAL = re.compile(r'^\s*(?:за\s+пункт\s*)?[—–:-]?\s*' + _NUM +
                         r'\s*балл\w*\s*(?:за\s+пункт)?\s*(?:,?\s*из\s+них)?\s*[:.,]?\s*$',
                         re.IGNORECASE)
# «Пункт №1 (5 баллов)», «Пункт а — 5 баллов» — заголовок части.
_PART_HEAD = re.compile(r'^пункт\s*№?\s*\(?([а-яa-z]|\d{1,2})\)?\s*[.:(—–-]*\s*' + _NUM +
                        r'\s*балл\w*\)?\s*[:.]?\s*$', re.IGNORECASE)
# Штрафы, условия и «по 1 баллу за каждый» — правила, а не пункты.
_RULE = re.compile(r'штраф|минус|снима|сниж|снят|вычита|вычес|неполн|\bпо\s+\d|\bпо\s+одному|'
                   r'при отсутстви|вместо|только\s+(?:верн|правильн)?\w*\s*ответ|'
                   r'дополнительн|бонус|альтернативн|или\s+\d|[-−]\s*\d+(?:[.,]\d+)?\s*балл\w*\s*$',
                   re.IGNORECASE)
# «Нет графика — -1 балл»: второй знак после тире — минус, это штраф.
_MINUS = re.compile(r'(?:→|—|–|-|:|\()\s*[-−–]\s*\d+(?:[.,]\d+)?\s*балл', re.IGNORECASE)
_IF = re.compile(r'^\W*(?:если|в случае|при этом|за кажд\w+ (?:арифм|ошиб))', re.IGNORECASE)
# Граница предложений: точка и дальше заглавная, скобка или число с баллами.
_SENTENCE = re.compile(r'(?<=[^\s.\d][.;])\s+(?=[(«"$]?[А-ЯЁA-Z]|' + _NUM + r'\s*балл)|'
                       r'(?<=балл),\s+(?=\d)|(?<=балла),\s+(?=\d)|(?<=баллов),\s+(?=\d)')


def _number(raw):
    return float(raw.replace(',', '.'))


def _clean(text):
    return text.strip().strip(' ;:—–').strip()


def _item(chunk):
    """Кусок строки → (текст, балл, открывает ли вложенный список) или None."""
    if _TOTAL.search(chunk) or _IF.match(chunk) or _MINUS.search(chunk):
        return None
    plus = _PLUS.match(chunk)
    if plus:
        return _clean(plus.group('text')), _number(plus.group(1)), True
    found = _HEAD.match(chunk)
    if found and len(_POINTS.findall(chunk)) == 1:
        text = found.group('text')
        return None if _RULE.search(text) else (_clean(text), _number(found.group(1)), False)
    found = _TAIL.match(chunk)
    if not found:
        return None
    text, rest = found.group('text'), found.group('rest')
    opens = bool(_OPENS.match(rest))
    if not (opens or _REST_OK.match(rest)) or _RULE.search(text):
        return None
    # Пояснение после балла («Если участник…») остаётся в тексте пункта.
    tail = rest.strip(' .;,:') if not opens else rest.strip(' ,:')
    return _clean(text) + ('. ' + tail if tail else ''), _number(found.group(2)), opens


def _chunks(line):
    """Строка → предложения; начало без своего балла остаётся с первым баллом."""
    out, start = [], 0
    for cut in _SENTENCE.finditer(line):
        if _OPENS.match(line[cut.start():].lstrip()) or not _POINTS.search(line[:cut.start()]):
            continue
        out.append(line[start:cut.start()])
        start = cut.end()
    return out + [line[start:]]


def _read(text):
    items, rules, declared = [], [], {}
    part, cover = '', None
    for raw in (text or '').splitlines():
        line = _STARS.sub('', raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        body = line.strip()
        bare = _BULLET.sub('', body)
        title = _PART_HEAD.match(bare)
        if title:
            part, cover = title.group(1).lower(), None
            declared.setdefault(part, _number(title.group(2)))
            continue
        head = _PART.match(body) or _PART.match(bare)
        if head and not indent:
            part, cover = head.group(1).lower(), None
            bare = (body if _PART.match(body) else bare)[head.end():].strip()
            if not bare:
                continue
        if cover is not None and (indent > cover[0] or not _BULLET.match(body)
                                  and not _POINTS.search(bare)):
            # Расшифровка пункта («из которых: …») — часть его текста.
            items[cover[1]]['text'] += '; ' + _clean(bare)
            continue
        cover = None
        total = _PART_TOTAL.match(bare)
        if total and part:
            declared.setdefault(part, _number(total.group(1)))
            continue
        numbers = _POINTS.findall(bare)
        if len(numbers) == 1 and part and _TOTAL.search(bare) and re.search(
                r'пункт|^\s*(?:всего|максим|итого)', bare, re.IGNORECASE):
            declared.setdefault(part, _number(numbers[0]))
            continue
        chunks = _chunks(bare)
        read = [_item(chunk) for chunk in chunks]
        for chunk, item in zip(chunks, read):
            if item is None:
                rules.append({'text': chunk.strip(), 'part': part})
                continue
            value = item[1]
            if value <= 0 or value * 2 != int(value * 2):
                rules.append({'text': chunk.strip(), 'part': part})
                continue
            code = _K.match(item[0])
            items.append({'code': 'K' + re.sub(r'\D', '', code.group(1)) if code else '',
                          'text': item[0][code.end():] if code else item[0],
                          'max': value, 'part': part})
            if item[2]:
                cover = (indent, len(items) - 1)
    # У части назван только итог («Пункт а — 5 баллов») — это и есть пункт.
    filled = {item['part'] for item in items}
    for part in [p for p in declared if p not in filled]:
        value = declared.pop(part)
        own = [r['text'] for r in rules if r['part'] == part]
        if value > 0 and value * 2 == int(value * 2):
            items.append({'code': '', 'text': 'Пункт %s%s' % (
                part, ': ' + ' '.join(own) if own else ''), 'max': value, 'part': part})
            rules = [r for r in rules if r['part'] != part]
    return items, rules, declared


def parse(text, maximum=None):
    """(пункты, правила) в форме `ai_check.parse_criteria` или None.

    Без `maximum` разбор принимается, только если у каждой части объявлен свой
    итог и он сошёлся: сверить сумму больше не с чем.
    """
    items, rules, declared = _read(text)
    if len(items) < 2:
        return None
    parts = {item['part'] for item in items}
    if any(abs(sum(i['max'] for i in items if i['part'] == part) - value) > 1e-6
           for part, value in declared.items()):
        return None
    if maximum is None:
        if not declared or parts != set(declared):
            return None
    elif abs(sum(i['max'] for i in items) - float(maximum)) > 1e-6:
        return None
    codes = [item['code'] for item in items]
    if not all(codes) or len(set(codes)) != len(codes):
        for number, item in enumerate(items, 1):
            item['code'] = 'K%d' % number
    for number, rule in enumerate(rules, 1):
        rule['code'] = 'П%d' % number
    return items, rules
