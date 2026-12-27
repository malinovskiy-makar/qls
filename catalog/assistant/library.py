"""Поиск по базе знаний для нового помощника: BM25 по словам запроса (22.12.2026).

Старый отбор (`evidence.methods_for`) ищет карточки по сигналам-регуляркам и не узнаёт шаг,
сказанный другими словами: на 74 перефразировках верных было 7, с шагом ученика 28, вместе с
BM25 49 (замер в отчёте Макара, 22.12.2026). Здесь запрос пишет модель, уже со словами шага, а
поиск считает BM25 по всем карточкам. Сигнал карточки, если совпал, добавляет вес.

Папка знаний лежит вне репозитория (`ASSISTANT_KNOWLEDGE_DIR`). Каждая карточка уходит модели с
происхождением и доверием: почти все они «предварительные» и критериями жюри не являются.
"""
import math
import re

from . import evidence

K1, B = 1.4, 0.7
LIMIT = 4
#: Поля карточек и их вес в тексте для поиска. `asks`: бытовые фразы ученика списком, модели их не отдаём.
_FIELDS = {'method': (('title', 3), ('signals', 2), ('probe', 1), ('method', 1), ('proof', 1), ('error', 1),
                      ('asks', 2)),
           'lore': (('title', 3), ('tags', 3), ('claim', 1)),
           'rule': (('trigger', 3), ('instruction', 1), ('example', 1)),
           'formula': (('title', 3), ('signals', 2), ('formula', 1), ('when', 1), ('mistake', 1), ('asks', 2))}
_FILES = {'formula': 'formulas.jsonl', 'method': 'methods.jsonl', 'lore': 'lore.jsonl', 'rule': 'rules.jsonl'}
_STOP = {'как', 'что', 'это', 'для', 'или', 'при', 'если', 'она', 'они', 'его', 'мне', 'меня', 'надо', 'нужно',
         'почему', 'зачем', 'где', 'когда', 'какой', 'какая', 'какие', 'задача', 'задачи', 'задачу', 'ученик',
         'спрашивает', 'объясни', 'объяснить', 'можно', 'быть', 'есть', 'нет', 'чтобы'}
_CACHE = {}


def roots(text):
    """Грубые корни слов: первые пять букв; обозначения (MR, IS) целиком."""
    out = []
    for w in re.findall(r'[а-яёa-z]+|\d+', (text or '').lower().replace('ё', 'е')):
        if (len(w) < 3 and not re.fullmatch(r'[a-z]{2}', w)) or w in _STOP:
            continue
        out.append(w[:5])
    return out


def _index(kind):
    rows = evidence._jsonl(_FILES[kind])
    hit = _CACHE.get(kind)
    if hit and hit[0] is rows:
        return hit[1]
    docs, freq = [], {}
    for row in rows:
        counts = {}
        for field, weight in _FIELDS[kind]:
            value = row.get(field) or ''
            for r in roots(' '.join(map(str, value)) if isinstance(value, list) else value):
                counts[r] = counts.get(r, 0) + weight
        docs.append((row, counts, sum(counts.values())))
        for r in counts:
            freq[r] = freq.get(r, 0) + 1
    average = sum(d[2] for d in docs) / len(docs) if docs else 1
    index = (docs, freq, average or 1)
    _CACHE[kind] = (rows, index)
    return index


def rank(query, kind, limit=LIMIT, floor=0.45):
    """Карточки вида `kind` по убыванию близости к запросу: [(вес, карточка)]. Слабее `floor` от лучшей не берём."""
    docs, freq, average = _index(kind)
    asked = list(dict.fromkeys(roots(query)))
    out = []
    for n, (row, counts, size) in enumerate(docs):
        score = 0.0
        for r in asked:
            tf = counts.get(r, 0)
            if tf:
                idf = math.log(1 + (len(docs) - freq[r] + 0.5) / (freq[r] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * size / average))
        if kind in ('method', 'formula') and score and row.get('signals'):
            try:
                score += 1.5 if re.search(row['signals'], query, re.I) else 0
            except re.error:
                pass
        if score > 0 and row.get('mode') != 'disabled':
            out.append((score, -n, row))
    out.sort(key=lambda x: (-x[0], -x[1]))
    best = out[0][0] if out else 0
    return [(s, row) for s, _, row in out[:limit] if s >= best * floor]


def formulas(text, limit=3):
    """Формулы справочника, чьи признаки прозвучали в тексте. Без совпавшего признака не берём: подсказка
    не по теме хуже, чем никакой. Слово берём с начала («склад» это не «вклад»), порядок по близости."""
    out = []
    for _, c in rank(text, 'formula', None, floor=0):
        try:
            if not re.search(r'(?<![а-яёa-z])(?:%s)' % (c.get('signals') or r'(?!)'), text, re.I):
                continue
        except re.error:
            continue
        out.append({'title': c.get('title', ''), 'formula': c.get('formula', ''), 'when': c.get('when', ''),
                    'common_mistake': c.get('mistake', ''), 'check': c.get('check', ''), 'source': c.get('source', '')})
        if len(out) == limit:
            break
    return out


def _method(c):
    teacher = c.get('role') == 'teacher'
    return {'kind': 'приём', 'title': c.get('title', ''), 'question': c.get('probe', ''),
            'method': c.get('method', ''), 'check': c.get('proof', ''), 'common_error': c.get('error', ''),
            'trust': ('методичка преподавателя' if teacher else 'черновик методички') + ', не критерий жюри'}


def cues(text, limit=1):
    """Приёмы, чей признак прозвучал в словах: их сервер отдаёт до первого круга, без вызова поиска.

    Только по признаку: на 30 фразах с терминами он дал 25 карточек, верных 24, на 35 посторонних ни одной, а порог
    по баллу пропускал посторонние (замер 27.12.2026). В длинном условии слабое совпадение отбрасываем."""
    out = []
    for score, c in rank(text, 'method', None, floor=0):
        if len(out) == limit or (score < 10 and len(text) > 200):
            break
        try:
            if c.get('signals') and re.search(c['signals'], text, re.I):
                out.append(_method(c))
        except re.error:
            continue
    return out


def search(query, about='subject'):
    """Что база знаний говорит о запросе. `about`: subject — приёмы, olympiad — справочник,
    talk — как вести разговор. Термины из словаря приходят всегда."""
    if not evidence.enabled():
        return []
    out = [{'kind': 'термин', 'term': g['term'], 'meaning': g['meaning'], 'note': g['note'],
            'trust': 'словарь сайта'} for g in evidence.glossary(query)]
    if about == 'olympiad':
        asked = evidence._seasons(query)
        fit = [c for _, c in rank(query, 'lore', 8)
               if not (asked and (own := evidence._seasons('%s %s' % (c.get('title'), c.get('tags')))) and not asked & own)]
        for c in fit[:3]:
            out.append({'kind': 'справочник', 'title': c.get('title', ''), 'claim': c.get('claim', ''),
                        'url': c.get('url', ''), 'season': c.get('season') or 'не указан',
                        'checked': c.get('checked'),
                        'trust': {'refresh_before_claim': 'открой страницу, прежде чем утверждать',
                                  'historical': 'прошлый сезон'}.get(c.get('mode'), 'подсказка, где искать')})
    elif about == 'talk':
        for _, c in rank(query, 'rule', 2):
            out.append({'kind': 'правило разговора', 'when': c.get('trigger', ''), 'do': c.get('instruction', ''),
                        'trust': 'методичка преподавателя'})
    else:
        out += [dict(f, kind='формула', trust='справочник по учебникам') for f in formulas(query, 2)]
        out += [_method(c) for _, c in rank(query, 'method', 3)]
    return out
