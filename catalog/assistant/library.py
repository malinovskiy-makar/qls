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
from datetime import date

from . import evidence, meaning, web

K1, B = 1.4, 0.7
LIMIT = 4
HEARD = 0.45
EXAMPLE_MAX = 900  # знаков разобранного примера в карточке приёма
BOOK_MAX = 1800  # знаков из учебника за один кусок
#: Поля карточек и их вес в тексте для поиска. `asks`: бытовые фразы ученика списком, модели их не отдаём.
_FIELDS = {'method': (('title', 3), ('signals', 2), ('probe', 1), ('method', 1), ('proof', 1), ('error', 1),
                      ('asks', 2)),
           'lore': (('title', 3), ('tags', 3), ('claim', 1)),
           'rule': (('trigger', 3), ('instruction', 1), ('example', 1)),
           'formula': (('title', 3), ('signals', 2), ('formula', 1), ('when', 1), ('mistake', 1), ('asks', 2)),
           'book': (('title', 4), ('subsection', 3), ('section', 2), ('text', 1)),
           'jury': (('asks', 3), ('rule', 2))}
_FILES = {'formula': 'formulas.jsonl', 'method': 'methods.jsonl', 'lore': 'lore.jsonl', 'rule': 'rules.jsonl',
          'book': 'books.jsonl', 'jury': 'jury_rules.jsonl'}
_STOP = {'как', 'что', 'это', 'для', 'или', 'при', 'если', 'она', 'они', 'его', 'мне', 'меня', 'надо', 'нужно',
         'почему', 'зачем', 'где', 'когда', 'какой', 'какая', 'какие', 'задача', 'задачи', 'задачу', 'ученик',
         'спрашивает', 'объясни', 'объяснить', 'можно', 'быть', 'есть', 'нет', 'чтобы',
         'работает', 'кто', 'такое'}
_CACHE = {}


_ENDING = re.compile(r'[аеиоуыэюяйь]+$')


def roots(text):
    """Грубые корни слов: без гласного окончания, первые пять букв; обозначения (MR, IS) целиком.

    Окончание снимаем, чтобы «школа», «школы» и «школу» были одним словом: у коротких слов оно попадает в пять букв.
    Замер 28.12 на 60 бытовых фразах: верная карточка первой у 31 вместо 27."""
    out = []
    for w in re.findall(r'[а-яёa-z]+|\d+', (text or '').lower().replace('ё', 'е')):
        if (len(w) < 3 and not re.fullmatch(r'[a-z]{2}', w)) or w in _STOP:
            continue
        stem = _ENDING.sub('', w) if w[0] > 'z' else w
        out.append((stem if len(stem) >= 3 else w)[:5])
    return out


#: Прибавка, когда просят определение: куску, чей заголовок только об этом слове («Что такое монопсония»), и меньшая
#: любому определению. Иначе первой приходит глава, где слово чаще.
HEADING, DEFINITION = 3.0, 1.0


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


def _signal(card, text, start=False):
    """Прозвучал ли признак карточки. `start`: только с начала слова («склад» это не «вклад»)."""
    try:
        return bool(card.get('signals') and re.search((r'(?<![а-яёa-z])(?:%s)' if start else '%s') % card['signals'], text, re.I))
    except re.error:
        return False


def rank(query, kind, limit=LIMIT, floor=0.45, least=1):
    """Карточки вида `kind` по убыванию близости к запросу: [(вес, карточка)]. Слабее `floor` от лучшей не берём.
    `least`: сколько разных слов запроса должно найтись в карточке, если её признак не прозвучал."""
    docs, freq, average = _index(kind)
    asked = list(dict.fromkeys(roots(query)))
    defines = kind == 'book' and re.search(r'что такое|что значит|что называ|определени', query or '', re.I)
    out = []
    for n, (row, counts, size) in enumerate(docs):
        score = 0.0
        for r in asked:
            tf = counts.get(r, 0)
            if tf:
                idf = math.log(1 + (len(docs) - freq[r] + 0.5) / (freq[r] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * size / average))
        if kind in ('method', 'formula', 'book', 'jury') and score:
            told = _signal(row, query)
            score += 1.5 if told else 0
            if defines:
                heading = set(roots(row.get('title')))
                score += (HEADING if heading and heading <= set(asked) else 0) + DEFINITION * (row.get('kind') == 'definition')
            if not told and sum(r in counts for r in asked) < min(least, len(asked)):
                continue
            if kind == 'book' and len(asked) == 1 and asked[0] not in roots('%s %s' % (row.get('title') or '', row.get('subsection') or '')):
                continue                # одно слово вопроса должно стоять в заголовке, а не мелькать в тексте
        if score > 0 and row.get('mode') != 'disabled':
            out.append((score, -n, row))
    out.sort(key=lambda x: (-x[0], -x[1]))
    best = out[0][0] if out else 0
    return [(s, row) for s, _, row in out[:limit] if s >= best * floor]


def _heard(text, kind):
    """(близость, карточка), чья бытовая фраза (`asks`) почти совпала со словами ученика, или (HEARD, None).

    Близость: доля общих слов с весом редкости. Длинный текст это условие, фразы с ним не сравниваем."""
    said = set(roots(text))
    if len(text) > 250 or len(said) < 2:
        return HEARD, None
    rows = evidence._jsonl(_FILES[kind])
    hit = _CACHE.get(('asks', kind))
    if not hit or hit[0] is not rows:
        asks = [(c, set(roots(a))) for c in rows if c.get('mode') != 'disabled' for a in c.get('asks') or ()]
        freq = {}
        for _, words in asks:
            for r in words:
                freq[r] = freq.get(r, 0) + 1
        hit = _CACHE[('asks', kind)] = (rows, asks, freq)
    _, asks, freq = hit

    def weight(words):
        return sum(math.log(1 + len(asks) / (1 + freq.get(r, 0))) for r in words)
    best, own = (HEARD, None), weight(said)
    for card, words in asks:
        both = said & words
        if len(both) > 1:
            near = 2 * weight(both) / (own + weight(words))
            if near >= best[0]:
                best = near, card
    return best


def _formula(c):
    return {'title': c.get('title', ''), 'formula': c.get('formula', ''), 'when': c.get('when', ''),
            'common_mistake': c.get('mistake', ''), 'check': c.get('check', ''), 'source': c.get('source', '')}


def formulas(text, limit=3):
    """Формулы справочника, чьи признаки прозвучали в тексте. Без совпавшего признака не берём: подсказка
    не по теме хуже, чем никакой. Порядок по близости."""
    return [_formula(c) for _, c in rank(text, 'formula', None, floor=0) if _signal(c, text, start=True)][:limit]


#: weco: наши короткие справки по понятиям, которых в учебниках нет или мало.
_BOOKS = {'safronov': 'учебник Сафронова', 'baharev': 'учебник Бахарева', 'weco': 'справка'}


def _both(query, kind, limit, vector):
    """Карточки по словам и по смыслу. По словам нужно хотя бы два общих: по одному приходит чужая глава."""
    found = [c for _, c in rank(query, kind, limit if vector is None else limit * 3, least=2)]
    near = [c for _, c in meaning.nearest(vector, kind, evidence._jsonl(_FILES[kind]), limit * 3)]
    cards = {id(c): c for c in found + near}
    return [cards[key] for key in meaning.blend([id(c) for c in found], [id(c) for c in near])[:limit]] if near else found[:limit]


def book(query, limit=1, vector=None):
    """Куски учебников по вопросу ученика."""
    vector = meaning.query(query) if vector is None else vector
    out = []
    for c in _both(query, 'book', limit, vector):
        pages = c.get('pages') or []
        row = {'kind': 'учебник', 'where': ', '.join(str(x) for x in (
            _BOOKS.get(c.get('book'), 'учебник'), c.get('section') or c.get('chapter'), pages and 'с. %s' % pages[0]) if x),
               'title': c.get('title', ''), 'text': web.excerpt(str(c.get('text') or ''), query, BOOK_MAX),
               'trust': 'учебник: определения и условия бери отсюда, но объясняй своими словами, дословно не больше одной фразы'}
        if c.get('book') == 'weco':
            row['kind'] = 'справка'
            row['trust'] = 'своя короткая справка, проверена: на учебник не ссылайся'
        if c.get('math_broken'):
            row['trust'] += '; формулы в этом куске могли испортиться, выведи их сам'
        if c.get('source_error'):       # кусок полезен целиком, неверно в нём одно место
            row['misprint'] = str(c['source_error'])[:400]
            row['trust'] += '; в misprint место, где в книге, скорее всего, опечатка: проверь сам и дай ученику верное'
        out.append(row)
    return out


def _method(c):
    teacher = c.get('role') == 'teacher'
    out = {'kind': 'приём', 'title': c.get('title', ''), 'question': c.get('probe', ''),
           'method': c.get('method', ''), 'check': c.get('proof', ''), 'common_error': c.get('error', ''),
           'trust': ('методичка преподавателя' if teacher else 'черновик методички') + ', не критерий жюри'}
    if c.get('example'):  # разобранный пример: короткое условие, шаги, ответ; в поиске не участвует
        out['example'] = str(c['example'])[:EXAMPLE_MAX]
    return out


def cues(text, limit=1):
    """Приёмы, чей признак прозвучал в словах: их сервер отдаёт до первого круга, без вызова поиска.

    Только по признаку: на 30 фразах с терминами он дал 25 карточек, верных 24, на 35 посторонних ни одной, а порог
    по баллу пропускал посторонние (замер 27.12.2026). В длинном условии слабое совпадение отбрасываем."""
    return [_method(c) for score, c in rank(text, 'method', None, floor=0)
            if _signal(c, text) and (score >= 10 or len(text) <= 200)][:limit]


def heard(text):
    """Формула или приём, узнанные по бытовым словам ученика: одна карточка, самая близкая из обоих видов."""
    (f_near, formula), (m_near, method) = _heard(text, 'formula'), _heard(text, 'method')
    if formula and f_near >= m_near:
        return [_formula(formula)]
    return [_method(method)] if method else []


def terms(text):
    """Слова олимпиадного сленга из текста с их значением."""
    return [{'kind': 'термин', 'term': g['term'], 'meaning': g['meaning'], 'note': g['note'],
             'trust': 'словарь сайта'} for g in evidence.glossary(text)]


def advice(query, limit=2, least=1, floor=0):
    """Правила методички, как вести такой разговор. `floor`: какой вес нужен, чтобы прийти без запроса модели."""
    return [{'kind': 'правило разговора', 'when': c.get('trigger', ''), 'do': c.get('instruction', ''),
             'trust': 'методичка преподавателя'} for score, c in rank(query, 'rule', limit, least=least) if score >= floor]


def jury_olympiad(text):
    """Олимпиада, названная в тексте: известная помощнику или любая из файла правил."""
    from .knowledge import named_olympiad

    said = set(roots(text))
    return named_olympiad(text) or next(
        (name for name in dict.fromkeys(c.get('olymp') or '' for c in evidence._jsonl(_FILES['jury']))
         if (words := set(roots(name)) - {'олимп'}) and words <= said), '')


def jury(query, olympiad, check=False, limit=3, core=5):
    """Правила жюри из официальных документов: как считают арифметическую ошибку, нужен ли график.

    Правила другой олимпиады не берём. `check`: идёт проверка работы, тогда нужны главные правила (отметка `core` в
    файле, у ВсОШ и Высшей пробы их по пять), а слова условия о них ничего не говорят."""
    from .knowledge import named_olympiad

    def ours(c):
        return (named_olympiad(c.get('olymp')) or c.get('olymp')) == olympiad
    if check:
        cards = [c for c in evidence._jsonl(_FILES['jury']) if c.get('core') and c.get('mode') != 'disabled' and ours(c)]
    else:
        near = [(score, c) for score, c in rank(query, 'jury', None, floor=0, least=2) if ours(c)]
        cards = [c for score, c in near if score >= near[0][0] * 0.45]
    return [{'kind': 'правило жюри', 'olympiad': olympiad, 'rule': c.get('rule', ''), 'stage': c.get('stage') or 'не указан',
             'season': c.get('seasons') or 'не указан', 'page': c.get('page'), 'url': c.get('source_url', ''),
             'checked': c.get('checked')} for c in cards[:core if check else limit]]


#: Сколько дней сверенной карточке верим без повторного открытия страницы: даты олимпиад меняют редко, но меняют.
LORE_FRESH_DAYS = 7


def lore_fresh(card, today):
    """Карточку недавно сверили со страницей, и она о нынешнем сезоне: страницу второй раз не открываем."""
    from olympiads.models import current_academic_year

    try:
        age = (today - date.fromisoformat(str(card.get('checked')))).days
    except ValueError:
        return False
    return (card.get('status') == 'проверено' and card.get('mode') == 'refresh_before_claim' and bool(card.get('url'))
            and card.get('season') == current_academic_year(today)
            and 0 <= age <= LORE_FRESH_DAYS)


def other_year(text):
    """В вопросе назван не нынешний учебный год: «в прошлом году», «в 2027/28», «25/26»."""
    from olympiads.models import current_academic_year

    now = current_academic_year()
    pairs = re.findall(r'\b(?:20)?(\d\d)\s*[/–-]\s*(?:20)?(\d\d)\b', text)
    pairs = {'%s/%s' % p for p in pairs if int(p[1]) == int(p[0]) + 1 and int(p[0]) > 15}
    years = set(re.findall(r'\b20(\d\d)\b(?!\s*[/–-]\s*\d)', text))
    return bool(pairs - {now[2:]} or years - {now[2:4], now[5:]}
                or re.search(r'(?:прошл|позапрошл|следующ|предыдущ)\w* (?:учебн\w* )?(?:год|сезон|раз)|через год|прошлогодн', text, re.I))


def _lore_year(card, query):
    """Сезон карточки не тот, о котором спросили: знать о нём полезно, выдавать за нужный нельзя."""
    from olympiads.models import current_academic_year

    season = re.fullmatch(r'20(\d\d)/(\d\d)', str(card.get('season') or ''))
    asked = {p for p in re.findall(r'\b(?:20)?(\d\d)\s*[/–-]\s*(?:20)?(\d\d)\b', query) if int(p[1]) == int(p[0]) + 1}
    if not season or (season.groups() in asked if asked else season[0] == current_academic_year() or other_year(query)):
        return ''
    return '; это сезон %s, на другой год его даты и пороги не переноси' % season[0]


def _lore_trust(card):
    if re.match('мнение', card.get('title', ''), re.I):
        return 'мнение тренеров, не правило: так и скажи; страницу открывать не нужно'
    return {'refresh_before_claim': 'открой страницу, прежде чем утверждать',
            'historical': 'прошлый сезон'}.get(card.get('mode'), 'подсказка, где искать')


def lore(query, limit=3, least=1):
    """Карточки олимпиадного справочника. Карточка другого сезона не подходит, если сезон назвали; `least`: сколько
    слов вопроса должно найтись в карточке."""
    asked = evidence._seasons(query)
    fit = [c for _, c in rank(query, 'lore', 8, least=least)
           if not (asked and (own := evidence._seasons('%s %s' % (c.get('title'), c.get('tags')))) and not asked & own)]
    return [{'kind': 'справочник', 'title': c.get('title', ''), 'claim': c.get('claim', ''), 'url': c.get('url', ''),
             'season': c.get('season') or 'не указан', 'checked': c.get('checked'),
             'trust': _lore_trust(c) + _lore_year(c, query), **({'fresh': True} if lore_fresh(c, date.today()) else {})} for c in fit[:limit]]


def search(query, about='subject'):
    """Что база знаний говорит о запросе. `about`: subject — приёмы, olympiad — справочник,
    talk — как вести разговор. Термины из словаря приходят всегда."""
    if not evidence.enabled():
        return []
    out = terms(query)
    if about == 'olympiad':
        out += lore(query)
    elif about == 'talk':
        out += advice(query)
    else:
        vector = meaning.query(query)
        out += [dict(_formula(c), kind='формула', trust='справочник по учебникам') for c in _both(query, 'formula', 2, vector)]
        out += [_method(c) for c in _both(query, 'method', 3, vector)] + book(query, 2, vector)
    return out
