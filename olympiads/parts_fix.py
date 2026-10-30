"""Пункты задач пакета олимпиад: что починить механически (день 30.10, Д1–Д3).

Модуль только РЕШАЕТ; пишут команды `dedupe_problem_parts`,
`split_statement_parts`, `strip_part_points`. Функции чистые: принимают
строки пунктов (словари `values()` модели `ProblemPart`) и тексты, базу не
трогают.

⚠️ ПРИНЦИП тот же, что у чистки S6 (ADR 0172): чинить только механическое и
однозначное. Числа, знаки и смысл не меняются; всё сомнительное — причина
«под вопросом», текст остаётся как был.
"""
import re

_WS = re.compile(r'\s+')


def squeeze(text):
    """Текст без пробелов и переводов строк — так сравниваются пункты."""
    return _WS.sub('', text or '')


# ── Д1: пункты записаны дважды ───────────────────────────────────────────

REASON_PART_CONFLICT = 'пункт с одной меткой записан дважды с разным текстом или баллами'
REASON_PART_SAME_TEXT = 'один текст пункта под разными метками'


def dedupe_plan(parts):
    """Какие пункты задачи — копии. `parts` — по порядку (`order`, `id`).

    Возвращает (`remove`, `reasons`): `remove` — {id копии: id оставленного};
    оставляется первый по порядку. Копия — та же метка, тот же текст, те же
    баллы, ответ и решение: удалить её значит ничего не потерять. Метка одна,
    а текст или баллы различаются — такие пункты не трогаем, причина в
    `reasons` («а) X, а) Y, а) X»: второй X уходит, Y остаётся под вопросом).
    """
    first = {}
    remove, reasons = {}, []
    for part in parts:
        key = (part['label'], squeeze(part['statement']), part['points'],
               squeeze(part['answer']), squeeze(part['solution']))
        if key in first:
            remove[part['id']] = first[key]
        else:
            first[key] = part['id']
    left = [p for p in parts if p['id'] not in remove]
    labels = [p['label'] for p in left]
    if len(set(labels)) < len(labels):
        reasons.append(REASON_PART_CONFLICT)
    left = [p for p in left if squeeze(p['statement'])]
    if len({squeeze(p['statement']) for p in left}) < len(left):
        reasons.append(REASON_PART_SAME_TEXT)
    return remove, reasons


def has_repeated_text(parts):
    """Мерка карточки Notion: один и тот же текст пункта встречается дважды."""
    texts = [squeeze(p['statement']) for p in parts if squeeze(p['statement'])]
    return len(set(texts)) < len(texts)


# ── Д2: текст пунктов ещё раз внутри условия ─────────────────────────────

REASON_SPLIT_MISMATCH = 'пункты в условии не совпали с пунктами задачи'
REASON_SPLIT_EMPTY = 'после пунктов в условии не осталось общей части'

# «(4 балла)», в том числе жирным, — пометка балла пункта.
BALLS = re.compile(r'[*_]*\(\s*(\d+(?:[.,]\d+)?)\s*балл\w*\s*\)[*_]*', re.IGNORECASE)
# Буквы-двойники по начертанию: метка «a)» латиницей в условии — та же «а)».
_TWINS = {'а': 'аa', 'a': 'аa', 'с': 'сc', 'c': 'сc', 'е': 'еe', 'e': 'еe',
          'о': 'оo', 'o': 'оo'}
_MARKUP = r'(?:\*\*|__|\*|_)?'
# Хоть немного общей части: буква или цифра.
_MEANINGFUL = re.compile(r'[0-9A-Za-zА-Яа-яЁё]')


# Порядковые метки: «1)», «а)», «a.» — одна метка разного вида (Д6, добивка 31.10).
_RU_ORDER = 'абвгдежзиклмнопрст'
_LAT_ORDER = 'abcdefghijklmnopqrs'


def _ordinal_kinds(label):
    """Та же метка другим видом: «а» → {«1», «a»}; «2» → {«б», «b»}. Иначе пусто."""
    low = label.lower()
    if low.isdigit():
        n = int(low)
    elif len(low) == 1 and low in _RU_ORDER:
        n = _RU_ORDER.index(low) + 1
    elif len(low) == 1 and low in _LAT_ORDER:
        n = _LAT_ORDER.index(low) + 1
    else:
        return set()
    kinds = {str(n)}
    if n <= len(_RU_ORDER):
        kinds |= {_RU_ORDER[n - 1], _LAT_ORDER[n - 1]}
    return kinds - {low}


def _label_pattern(label):
    """Метка пункта в начале строки: «а)», «(а)», «**а)**», «- а.», «1)», «1.».

    Вид метки не важен (решение владельца 31.10): регистр, латинский двойник
    по начертанию и порядковый номер другим алфавитом («1)» = «а)» = «A.»).
    """
    label = (label or '').strip().rstrip(').').lstrip('(')
    if not label:
        return None
    # Регистр метки не важен: пункт «b», в условии «B.».
    first = _TWINS.get(label[0].lower())
    head = '[{}]'.format(first) if first else re.escape(label[0])
    kinds = ''.join('|' + re.escape(k) for k in sorted(_ordinal_kinds(label)))
    body = '(?i:' + head + re.escape(label[1:]) + kinds + ')'
    return (r'[ \t]*(?:[-*•+][ \t]+)?' + _MARKUP + r'\(?' + _MARKUP + body
            + r'\s*[).]' + _MARKUP)


def _loose(text):
    """Регулярное выражение текста без учёта пробелов между знаками."""
    return r'\s*'.join(re.escape(ch) for ch in squeeze(text))


def _points_of(match):
    return float(match.group(1).replace(',', '.'))


def split_plan(statement, parts):
    """Где в условии лежит блок пунктов, если он — ровно пункты задачи.

    Возвращает (новое условие или None, причина или None). Решение владельца
    31.10 (Д6): блок пунктов вырезается из ЛЮБОГО места условия — текст до
    блока и после него (сноски «¹Вероятность…») остаётся, склеенный одним
    абзацным переносом. Блок обязан состоять из меток и текстов пунктов по
    порядку — без учёта пробелов, вида метки («A.» / «a)» / «а)»), пометки
    «(N балла)» у пункта с баллом N и концевых «;», «.», «,» у варианта.
    Лишний абзац внутри блока, другой порядок, рисунок или любой другой знак —
    не совпало: условие не трогаем. Пунктов внутри условия нет вовсе — (None, None).
    """
    span, reason = find_block(statement, parts)
    if span is None:
        return None, reason
    return glue(statement, span), None


def find_block(statement, parts):
    """(начало, конец) блока пунктов в условии или (None, причина)."""
    statement = statement or ''
    patterns = [_label_pattern(p['label']) for p in parts]
    if not parts or not any(part_inside(statement, p, pat) for p, pat in zip(parts, patterns)):
        return None, None
    if None in patterns or not all(squeeze(p['statement']) for p in parts):
        return None, REASON_SPLIT_MISMATCH
    for start in re.finditer(r'(?m)^' + patterns[0], statement):
        pos = start.start()
        end = _match_tail(statement, pos, parts, patterns)
        if end is None:
            continue
        if not _MEANINGFUL.search(statement[:pos]):
            return None, REASON_SPLIT_EMPTY
        return (pos, end), None
    return None, REASON_SPLIT_MISMATCH


# Короче — текст пункта сам по себе не довод: «вырастет», «2», «20 руб»
# встречаются в условии и без всяких пунктов.
INSIDE_MIN = 25


def part_inside(statement, part, pattern=None):
    """Текст пункта лежит в условии: строкой «метка + текст» или длинным куском."""
    text = squeeze(part['statement'])
    if not text:
        return False
    if len(text) >= INSIDE_MIN and text[:60] in squeeze(statement):
        return True
    pattern = pattern or _label_pattern(part['label'])
    if not pattern:
        return False
    body = _loose(_no_end_punct(part['statement']))
    return bool(body and re.search(r'(?m)^' + pattern + r'\s*(?:' + BALLS.pattern + r')?\s*'
                                   + body, statement, re.IGNORECASE))


def glue(statement, span):
    """Условие без блока: текст до и после блока через один абзацный перенос."""
    head = statement[:span[0]].rstrip()
    rest = statement[span[1]:].strip()
    return head + ('\n\n' + rest if rest else '')


_END_PUNCT = re.compile(r'[;.,]+(?=[ \t]*(?:\n|$))')


def _no_end_punct(text):
    """Без «;», «.», «,» в концах строк — так варианты сравниваются (Д6)."""
    return _END_PUNCT.sub('', (text or '').rstrip())


def _match_tail(statement, pos, parts, patterns):
    """Блок `statement[pos:]` начинается ровно с пунктов по порядку? Конец блока или None.

    После блока может идти текст, но только с новой строки.
    """
    for part, pattern in zip(parts, patterns):
        label = re.compile(r'\s*' + pattern).match(statement, pos)
        if not label:
            return None
        pos = label.end()
        body = r'\s*' + _loose(_no_end_punct(part['statement'])) + r'[ \t]*[;.,]*'
        text = re.compile(body).match(statement, pos)
        if not text:
            balls = re.compile(r'\s*' + BALLS.pattern, re.IGNORECASE).match(statement, pos)
            if (not balls or part['points'] is None
                    or _points_of(balls) != float(part['points'])):
                return None
            text = re.compile(body).match(statement, balls.end())
            if not text:
                return None
        pos = text.end()
    if not re.compile(r'[ \t]*(?:\n|$)').match(statement, pos):
        return None
    return pos


def tail_is_parts(tail, parts):
    """Независимая сверка «ни одного знака не потеряно».

    Из вырезанного блока убираются метки пунктов (в начале строк) и пометки
    «(N балла)»; что осталось, без пробелов и концевых «;», «.», «,» строк,
    обязано совпасть со склеенными текстами пунктов (тоже без пометок баллов
    и концевых знаков).
    """
    rest = tail
    for part in parts:
        pattern = _label_pattern(part['label'])
        rest = re.sub(r'(?m)^' + pattern, '', rest, count=1)
    rest = _no_end_punct(BALLS.sub('', rest))
    glued = ''.join(_no_end_punct(BALLS.sub('', p['statement'])) for p in parts)
    return squeeze(rest) == squeeze(glued)


# ── Д3: «(4 балла)» в начале текста пункта ───────────────────────────────

REASON_POINTS_DIFFER = 'пометка баллов в тексте пункта расходится с баллами пункта'
REASON_POINTS_MARKUP = 'пометка баллов пункта внутри разметки'

_LEAD_POINTS = re.compile(
    r'\s*(?P<pre>[*_]*)\(\s*(?P<n>\d+(?:[.,]\d+)?)\s*балл\w*\s*\)(?P<post>[*_]*)\s*',
    re.IGNORECASE)


def points_plan(part):
    """(новый текст или None, баллы для пустого поля или None, причина или None).

    Пометка «(N балл…)» в начале текста при `points = N` убирается — баллы
    экран показывает отдельно. `points` пусто — ставится N. N ≠ `points` —
    причина, текст не трогаем. Пометка, разрывающая разметку («**(4 балла)
    Найдите**»), — тоже причина: убрать её значит сломать жирный шрифт.
    """
    match = _LEAD_POINTS.match(part['statement'] or '')
    if not match:
        return None, None, None
    rest = part['statement'][match.end():]
    if match.group('pre') != match.group('post'):
        return None, None, REASON_POINTS_MARKUP
    if not _MEANINGFUL.search(rest):
        return None, None, REASON_POINTS_DIFFER
    number = float(match.group('n').replace(',', '.'))
    if part['points'] is None:
        return rest, match.group('n').replace(',', '.'), None
    if float(part['points']) != number:
        return None, None, REASON_POINTS_DIFFER
    return rest, None, None


# ── Д4: «(отмечено)» — ключ теста, видимый ученику ───────────────────────

MARK = re.compile(r'\(\s*отмечено\s*\)', re.IGNORECASE)
_MARK_WITH_SPACE = re.compile(r'[ \t]*\(\s*отмечено\s*\)', re.IGNORECASE)
# «+» перед вариантом («+1)», «- +б)») — тоже отметка верного; правилом не снимается.
_PLUS_OPTION = re.compile(r'(?m)^[ \t]*(?:[-*•][ \t]*)?\+[ \t]*\(?[0-9A-Za-zА-Яа-яЁё]{1,3}[).]')
_PLUS_PART = re.compile(r'\A\s*\+')
_LINE_LABEL = re.compile(r'\A[ \t]*(?:[-*•][ \t]*)?(?:\*\*|__)?\(?[0-9A-Za-zА-Яа-яЁё]{1,3}[).](?:\*\*|__)?')

REASON_MARK_NO_OPTIONS = 'отмечен вариант, но варианты не пунктами задачи (или метки пунктов повторяются)'
REASON_MARK_STATEMENT = 'отметка в условии не совпала ни с одним отмеченным пунктом'
REASON_MARK_PLUS = '«+» перед вариантом: тоже отметка верного, снять правилом нельзя'
REASON_MARK_SEVERAL = 'отмечено несколько вариантов, а тест на один ответ'
REASON_MARK_NUMERIC = 'отмечен вариант у теста с числовым ответом'
REASON_MARK_ANSWER = 'ответ задачи не совпадает с отметкой'

TYPE_SINGLE = 'тест: один ответ'
TYPE_BOOLEAN = 'тест: верно/неверно'
TYPE_MULTI = 'тест: все верные'
_ONE_ANSWER_TYPES = (TYPE_SINGLE, TYPE_BOOLEAN, 'единственный_выбор', 'верно_неверно')
_MULTI_TYPES = (TYPE_MULTI, 'множественный_выбор')


def _bare(text):
    """Текст варианта для сравнения: без отметки, пробелов и знака в конце."""
    return squeeze(MARK.sub('', text or '')).rstrip(';.,')


def marks_plan(problem, parts):
    """Ключ теста из «(отмечено)». `problem` — словарь: statement, answer, problem_type.

    Возвращает None (отметок нет), {'reason': …} или правку: новое условие,
    тексты пунктов без отметки, ответ задачи, ответы пунктов, тип теста.
    Пишется только в пустые поля; непустой ответ, расходящийся с отметкой, —
    причина, ничего не меняем.
    """
    from problems.answer_check import label_set, normalize_label

    statement = problem['statement'] or ''
    marked = [p for p in parts if MARK.search(p['statement'] or '')]
    if not marked and not MARK.search(statement):
        return None
    labels = [normalize_label(p['label']) for p in parts]
    # Отметка только в условии: строка «2) бензин; (отмечено)» отмечает пункт
    # с той же меткой и тем же текстом.
    for line in statement.splitlines():
        head = _LINE_LABEL.match(line)
        if not MARK.search(line) or not head:
            continue
        label = normalize_label(head.group().strip(' \t-*•_').lstrip('('))
        text = _bare(line[head.end():])
        for part in parts:
            if (normalize_label(part['label']) == label and _bare(part['statement']) == text
                    and part not in marked):
                marked.append(part)
    marked.sort(key=parts.index)
    if len(parts) < 2 or not all(labels) or len(set(labels)) != len(labels) or not marked:
        return {'reason': REASON_MARK_NO_OPTIONS}
    if _PLUS_OPTION.search(statement) or any(_PLUS_PART.match(p['statement'] or '')
                                             for p in parts):
        return {'reason': REASON_MARK_PLUS}
    marked_texts = {_bare(p['statement']) for p in marked}
    for line in statement.splitlines():
        if MARK.search(line) and _bare(_LINE_LABEL.sub('', line)) not in marked_texts:
            return {'reason': REASON_MARK_STATEMENT}
    correct = [p['label'] for p in marked]
    kind = problem['problem_type'] or ''
    if kind in ('тест: числовой ответ', 'тест: короткий ответ'):
        return {'reason': REASON_MARK_NUMERIC}
    if kind in _ONE_ANSWER_TYPES and len(correct) > 1:
        return {'reason': REASON_MARK_SEVERAL}
    if not kind:
        if len(correct) > 1:
            kind = TYPE_MULTI
        elif {_bare(p['statement']).lower() for p in parts} <= {'верно', 'неверно'}:
            kind = TYPE_BOOLEAN
        else:
            kind = TYPE_SINGLE
    elif kind not in _ONE_ANSWER_TYPES + _MULTI_TYPES:
        return {'reason': REASON_MARK_NO_OPTIONS}
    wanted = {normalize_label(label) for label in correct}
    answer = (problem['answer'] or '').strip()
    if answer and label_set(answer, [p['label'] for p in parts]) != wanted:
        return {'reason': REASON_MARK_ANSWER}
    part_answers = {}
    for part in parts:
        verdict = 'верно' if normalize_label(part['label']) in wanted else 'неверно'
        own = normalize_label(part['answer'])
        if own and own != verdict:
            return {'reason': REASON_MARK_ANSWER}
        if not own:
            part_answers[part['id']] = verdict
    return {
        'statement': _MARK_WITH_SPACE.sub('', statement),
        'parts': {p['id']: _MARK_WITH_SPACE.sub('', p['statement'])
                  for p in parts if MARK.search(p['statement'] or '')},
        'answer': answer or ', '.join(correct),
        'answer_was_empty': not answer,
        'part_answers': part_answers,
        'problem_type': kind,
        'type_was_empty': not problem['problem_type'],
    }
