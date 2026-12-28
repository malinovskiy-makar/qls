"""Поиск помощника по смыслу: вторая нога рядом с BM25 (28.12.2026, ADR 0188).

Слова ученика и слова учебника разные: «фирма одна нанимает всех в городе» это монопсония. Вектор запроса считает сервис
`search` (тот же, что у каталога), векторы задач лежат в `Problem.embedding`, а векторы карточек базы знаний и кусков
учебников в её же папке, парой `vectors.npy` и `vectors.json` (команда `assistant_vectors`). Нет сервиса, файла или
вектора: работает один BM25, ход никого не ждёт.
"""
import hashlib
import json
import logging
import os

import numpy as np
from django.conf import settings

from problems.embedding_config import EMBEDDING_DIM, EMBEDDING_MODEL_BUILD

logger = logging.getLogger(__name__)

#: Слияние двух списков по местам (RRF), как в catalog/hybrid.py: шкалы косинуса и BM25 не сравнить.
RRF_K = 60
#: Длинное условие режем: модель берёт до 8 тысяч токенов, а время растёт с длиной.
QUERY_MAX = 2500
_FILE = {'stamp': None, 'cards': {}, 'sets': {}}


def enabled():
    return bool(getattr(settings, 'ASSISTANT_MEANING', False))


def floor(kind):
    """Косинус, ниже которого сосед по смыслу случаен."""
    return float(settings.ASSISTANT_MEANING_MIN.get(kind, 0.6))


def unit(rows):
    norms = np.linalg.norm(rows, axis=-1, keepdims=True)
    return (rows / np.where(norms == 0, 1, norms)).astype(np.float32)


def query(text):
    """Вектор запроса длины 1 или None."""
    from catalog import search_client

    text = ' '.join((text or '').split())[:QUERY_MAX]
    if not enabled() or not text:
        return None
    try:
        return unit(search_client.encode_one(text))
    except search_client.SearchServiceUnavailable as exc:
        logger.info('assistant: поиск по смыслу недоступен: %s', exc)
        return None


def stored(raw):
    """Вектор из `Problem.embedding` длины 1 или None."""
    raw = bytes(raw or b'')
    return unit(np.frombuffer(raw, dtype=np.float32)) if len(raw) == EMBEDDING_DIM * 4 else None


def blend(*lists):
    """Списки ключей, каждый от лучшего к худшему → один порядок."""
    score = {}
    for keys in lists:
        for place, key in enumerate(keys):
            score[key] = score.get(key, 0) + 1 / (RRF_K + place + 1)
    return sorted(score, key=lambda key: -score[key])


# ─── Карточки базы знаний и куски учебников ────────────────────────────────

def text_of(kind, card):
    """Что из карточки уходит в вектор. Правка полей или карточки меняет отпечаток, старый вектор не подходит."""
    fields = {'method': ('title', 'probe', 'method', 'error', 'asks'), 'formula': ('title', 'when', 'mistake', 'asks'),
              'book': ('section', 'subsection', 'title', 'text')}[kind]
    said = (card.get(f) or '' for f in fields)
    return '\n'.join(' '.join(map(str, x)) if isinstance(x, list) else str(x) for x in said if x)[:4000]


def mark(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _cards():
    """{(вид, отпечаток текста): вектор}: файл перечитывается, когда его заменили."""
    folder = getattr(settings, 'ASSISTANT_KNOWLEDGE_DIR', '') or ''
    names = [os.path.join(folder, n) for n in ('vectors.npy', 'vectors.json')]
    if not folder or not all(os.path.isfile(n) for n in names):
        return {}
    stamp = (folder, *(os.path.getmtime(n) for n in names))
    if _FILE['stamp'] != stamp:
        cards = {}
        try:
            with open(names[1], encoding='utf-8') as fh:
                about = json.load(fh)
            rows = np.load(names[0], allow_pickle=False)
            if about['build'] == EMBEDDING_MODEL_BUILD and rows.shape == (len(about['keys']), EMBEDDING_DIM):
                cards = dict(zip(map(tuple, about['keys']), unit(rows.astype(np.float32))))
            else:
                logger.warning('assistant: векторы базы знаний другой сборки или длины, ищем по словам')
        except (OSError, ValueError, KeyError, TypeError):
            logger.exception('assistant: векторы базы знаний не прочитались')
        _FILE.update(stamp=stamp, cards=cards, sets={})
    return _FILE['cards']


def nearest(vector, kind, rows, limit):
    """[(косинус, карточка)] вида `kind` ближе порога, от ближней к дальней."""
    cards = _cards() if vector is not None else {}
    if not cards:
        return []
    hit = _FILE['sets'].get(kind)
    if not hit or hit[0] is not rows:
        have = [(r, cards[key]) for r in rows if r.get('mode') != 'disabled' and (key := (kind, mark(text_of(kind, r)))) in cards]
        hit = _FILE['sets'][kind] = (rows, [r for r, _ in have], np.stack([v for _, v in have]) if have else None)
    _, own, matrix = hit
    if matrix is None:
        return []
    near = matrix @ vector
    return [(float(near[n]), own[n]) for n in np.argsort(-near)[:limit] if near[n] >= floor(kind)]
