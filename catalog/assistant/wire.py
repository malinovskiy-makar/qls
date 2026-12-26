r"""Ответ модели: обычный текст Markdown с LaTeX и служебные строки под чертой (22.12.2026).

Раньше ответ ехал внутри JSON, и формулы гибли: «\frac» и «\beta» читались как управляющий
символ с обрубком «rac», «eta», а «\pi» и «\(» роняли разбор целиком. Теперь модель пишет текст,
а под отдельной строкой `===` — служебные строки «имя: значение». Текст идёт без изменений.

JSON по-прежнему понимаем (заглушки, другие поставщики). Одинарные слэши в нём чинит `_loads`.
"""
import json
import re

CUT = re.compile(r'^\s*={3,}\s*$', re.M)
FIELD = re.compile(r'^\s*(evidence|actions|question|clarify|conflict|diagnostic)\s*:\s*(.*)$', re.I)
EMPTY = {'', '-', '—', 'нет', 'null', 'none', 'пусто', '[]'}
# Команды TeX, чьи первые буквы совпадают с управляющими символами JSON: \n, \t, \r.
_TEX = (r'n(?:u|e|eq|abla|ot|i|mid|leq|geq|less|gtr|olimits|ewline)|'
        r't(?:ext\w*|imes|au|heta|o|frac|ilde|op|riangle\w*|herefore)|'
        r'r(?:ho|ight\w*|angle|ceil|floor|brace|m)')
_SLASH = re.compile(r'\\(\\|"|/|u[0-9a-fA-F]{4}|(?:%s)(?![a-zA-Z])|[nrt]|.)' % _TEX, re.S)
_LOST = re.compile('[\x08\x0c]|\t(?:ext|imes|au|heta|frac)|\r(?:ho|ight|angle)|\n(?:u|eq|abla)(?![a-zA-Zа-яё])')


def _fix(match):
    tail = match.group(1)
    if tail in ('\\', '"', '/', 'n', 'r', 't') or re.fullmatch('u[0-9a-fA-F]{4}', tail):
        return match.group(0)
    return '\\\\' + tail


def _loads(text):
    try:
        data = json.loads(text)
        if not _LOST.search(' '.join(str(v) for v in data.values()) if isinstance(data, dict) else ''):
            return data
    except ValueError:
        data = None
    try:
        return json.loads(_SLASH.sub(_fix, text), strict=False)
    except ValueError:
        return data


def _ids(value):
    return [x for x in re.split(r'[,\s]+', value) if x.lower() not in EMPTY]


def parse(raw):
    """Сырой текст модели → {'reply', 'evidence_ids', 'action_ids', 'clarify', …}."""
    text = (raw or '').strip()
    body = text
    if body.startswith('```') and body.endswith('```'):
        body = body.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
    if body.startswith('{'):
        data = _loads(body)
        return data if isinstance(data, dict) else {'reply': None}
    cuts = list(CUT.finditer(text))
    out = {'reply': text, 'evidence_ids': [], 'action_ids': [], 'clarify': None}
    if cuts:
        tail = [FIELD.match(line) for line in text[cuts[-1].end():].splitlines() if line.strip()]
        # Черта без служебных строк — часть ответа, а не хвост.
        if all(tail):
            out['reply'] = text[:cuts[-1].start()].rstrip()
            for m in tail:
                name, value = m.group(1).lower(), m.group(2).strip()
                if name == 'evidence':
                    out['evidence_ids'] = _ids(value)
                elif name == 'actions':
                    out['action_ids'] = _ids(value)
                elif value.lower() not in EMPTY:
                    key = 'next_question' if name == 'question' else name
                    out[key] = value.lower() in ('да', 'true', 'yes') if name == 'conflict' else value
    if not out['reply']:
        out['reply'] = None
    return out
