"""Второе мнение о намерении: наивный Байес по корням и кусочкам слов.

Правила в `policy.py` точны, но узнают только то, что в них записано. Слепой
замер на новых репликах (ночь 20.12.2026) показал: правила верны в 65 %
случаев, а промахиваются там, где ученик пишет транслитом, по-английски или
словами, которых в правилах нет («норм?», «бред, пересчитай», «засчитайте»).
Здесь — статистика по размеченным примерам: какие куски слов чаще встречаются
в каком классе. Без библиотек, без сети, за 0 ₽, детерминированно.

Где применяется (`policy.intent_of`): только когда правила молчат и сервер
иначе выбрал бы намерение по умолчанию. Тур классификатор открывает с более
высоким порогом (`looks_like_tour`): ложный тур закрывает помощь, пропущенный —
даёт подсказку на туре.

Примеры — `data/intents.jsonl`: синтетические реплики, без данных учеников.
Перед правкой примеров — экзамен `manage.py assistant_exam` до и после.
"""
import json
import math
import os
import re
from collections import Counter, defaultdict

DATA = os.path.join(os.path.dirname(__file__), 'data', 'intents.jsonl')
_MODEL = {}

#: Латиница транслитом → кириллица: «obyasni chto takoe» читается как «объясни что такое».
_TRANSLIT = (('shch', 'щ'), ('sch', 'щ'), ('zh', 'ж'), ('ch', 'ч'), ('sh', 'ш'), ('kh', 'х'),
             ('ya', 'я'), ('yu', 'ю'), ('yo', 'ё'), ('ts', 'ц'), ('a', 'а'), ('b', 'б'),
             ('v', 'в'), ('g', 'г'), ('d', 'д'), ('e', 'е'), ('z', 'з'), ('i', 'и'), ('y', 'ы'),
             ('k', 'к'), ('l', 'л'), ('m', 'м'), ('n', 'н'), ('o', 'о'), ('p', 'п'), ('r', 'р'),
             ('s', 'с'), ('t', 'т'), ('u', 'у'), ('f', 'ф'), ('h', 'х'), ('c', 'к'), ('w', 'в'),
             ('j', 'й'), ('q', 'к'), ('x', 'кс'))
_ENGLISH = {'solve', 'solution', 'answer', 'full', 'check', 'correct', 'right', 'wrong',
            'hint', 'explain', 'why', 'what', 'find', 'tasks', 'task', 'problem', 'problems',
            'plan', 'help', 'please', 'pls', 'plz', 'show', 'give', 'is', 'this', 'me', 'my',
            'the', 'a', 'an', 'how', 'to', 'do', 'it', 'ok', 'lol', 'bro', 'vote'}


def _translit(word):
    if word in _ENGLISH or not re.fullmatch(r'[a-z]+', word):
        return word
    out = word
    for lat, cyr in _TRANSLIT:
        out = out.replace(lat, cyr)
    return out


def to_cyrillic(text):
    """Транслит латиницей в кириллицу по словам; английские слова как есть."""
    return re.sub(r'[a-z]+', lambda m: _translit(m.group(0)), (text or '').lower())


def features(text, surface=''):
    """Корни слов (5 букв), кусочки по 3–4 буквы внутри слова, знак вопроса, экран."""
    words = [_translit(w) for w in re.findall(r'[а-яёa-z]+|\d+|\?|!', (text or '').lower())]
    out = []
    for w in words:
        if w in ('?', '!'):
            out.append('punct:' + w)
            continue
        if w.isdigit():
            out.append('num')
            continue
        out.append('w:' + w[:5])
        padded = '<%s>' % w
        for n in (3, 4):
            out += ['c:' + padded[i:i + n] for i in range(len(padded) - n + 1)]
    for a, b in zip(words, words[1:]):
        out.append('b:%s_%s' % (a[:4], b[:4]))
    if surface:
        out.append('surface:' + surface)
    return out


def train(rows):
    """rows: [{intent, surface, text}] → модель (частоты по классам)."""
    prior, counts, totals = Counter(), defaultdict(Counter), Counter()
    vocab = set()
    for row in rows:
        label = row['intent']
        prior[label] += 1
        for f in features(row['text'], row.get('surface', '')):
            counts[label][f] += 1
            totals[label] += 1
            vocab.add(f)
    return {'prior': prior, 'counts': counts, 'totals': totals, 'vocab': len(vocab) or 1,
            'n': sum(prior.values()), 'seen': vocab}


def _load():
    try:
        stamp = os.path.getmtime(DATA)
    except OSError:
        return None
    if _MODEL.get('stamp') != stamp:
        with open(DATA, encoding='utf-8') as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        _MODEL.update(stamp=stamp, model=train(rows))
    return _MODEL['model']


#: Доля корней реплики, встречавшихся в примерах. Меньше — классификатор гадает.
MIN_COVERAGE = 0.5
#: Вероятность, с которой мнение классификатора принимается; для отказов строже.
MIN_P = 0.9
MIN_P_REFUSAL = 0.97


#: У открытой задачи почти всё — разговор о ней. Увести в план, справку, поиск,
#: поддержку или отказ там могут только правила: вероятности наивного Байеса
#: на коротких репликах близки к единице и не отличают «Покажи контрпример»
#: от «покажи чужое решение» (экзамен r4, диалог 06).
SUBJECT = ('hint', 'explain', 'solve', 'check', 'dispute')


def opinion(text, surface='', model=None):
    """Намерение, если классификатор уверен и знает слова реплики; иначе ''."""
    model = model or _load()
    if not model or not model['n']:
        return ''
    words = [f for f in features(text) if f.startswith('w:')]
    if not words or sum(f in model['seen'] for f in words) / len(words) < MIN_COVERAGE:
        return ''
    guess, p = predict(text, surface, model)
    need = MIN_P_REFUSAL if guess in ('privacy', 'refuse') else MIN_P
    if surface == 'card' and guess not in SUBJECT:
        return ''
    return guess if p >= need else ''


def predict(text, surface='', model=None):
    """(намерение, вероятность) или ('', 0) без примеров."""
    model = model or _load()
    if not model or not model['n']:
        return '', 0.0
    feats = features(text, surface)
    scores = {}
    for label, n in model['prior'].items():
        total, cnt = model['totals'][label], model['counts'][label]
        s = math.log(n / model['n'])
        for f in feats:
            s += math.log((cnt[f] + 0.5) / (total + 0.5 * model['vocab']))
        scores[label] = s
    best = max(scores, key=scores.get)
    top = scores[best]
    norm = sum(math.exp(v - top) for v in scores.values())
    return best, 1.0 / norm
