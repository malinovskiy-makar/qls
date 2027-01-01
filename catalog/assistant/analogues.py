"""Похожие решённые задачи банка: образец метода для модели (28.12.2026, ADR 0186).

Карточки приёмов говорят, что сделать, а как это пишут на олимпиаде, видно только по авторскому решению. Поэтому
перед разбором, проверкой и намёком модель получает одно-два решения близких задач.

* Открыта задача каталога: берём заранее посчитанные `similar_problems` (плотный поиск, `cache_similar`).
* Своё условие: BM25 по условиям, темам и решениям, рядом поиск по смыслу (meaning.py), если он включён.

Указатель держим в памяти процесса массивами чисел (около 5 байт на слово задачи), строим в фоне: пока он не готов,
ход идёт без образцов и никого не ждёт. Видны только задачи каталога с проверенным решением.
"""
import logging
import math
import re
import threading
import time
from array import array
from bisect import bisect_left

import numpy as np
from django.conf import settings
from django.db import connection
from django.db.models import Q

from problems import problem_types

from . import guard, library, meaning

logger = logging.getLogger(__name__)

LIMIT = 2
#: Короче этого решение не показывает хода: «Ответ: 40».
SOLUTION_MIN = 200
STATEMENT_MAX, SOLUTION_MAX, CRITERIA_MAX = 900, 2400, 2000
#: Доля веса слов запроса, найденных в задаче. Замер 28.12.2026 на полном банке: от 0,78 соседи полезные, около 0,4
#: половина промахов.
NEAR = 0.45
#: Почти все слова совпали в обе стороны: ученик прислал условие самой этой задачи.
SAME = 0.8
QUERY_ROOTS = 60
#: Слово чаще чем в такой доле задач ничего не различает, а список у него самый длинный.
COMMON = 0.3
#: Условия двух образцов совпали на столько: это варианты одной задачи, второй раз решение не нужно.
TWINS = 0.6
REFRESH_SECONDS = 6 * 3600
K1, B = 1.4, 0.7
#: Олимпиадные задачи, где к решению приклеен конец соседней или стоит решение чужой (сверено по отрывкам 28.12.2026).
#: Банк ИИ не правит (ADR 0005), поэтому помощник им просто не верит. Исправили в банке: номер отсюда убрать.
SHIFTED = frozenset((
    70586, 71089, 71091, 72567, 72724, 73744, 73748, 73764, 73954, 73955, 74146, 74153, 74161, 74184, 74195, 74196, 74200, 74209,
    74330, 74331, 74336, 74933, 75038, 75914, 75924, 75925, 75927, 76031, 76037, 76039, 76042, 76044, 76047, 76183, 76916, 76917))
_LOCK = threading.Lock()
_STATE = {'index': None, 'built': 0.0, 'busy': False}


def enabled():
    return bool(getattr(settings, 'ASSISTANT_ANALOGUES', False))


def _pool():
    """Задачи с решением, которому можно верить: каталог и чистые задания показанных комплектов олимпиад.

    Задачи комплектов скрыты в каталоге до ревью, но в разделе олимпиад открыты, а решения и критерии у них от
    организаторов: это лучшие образцы. Ученику их помощник не показывает, они идут только модели."""
    from django.db.models import Exists, OuterRef
    from django.db.models.functions import Length

    from olympiads.models import OlympiadVariant, OlympiadVariantItem
    from problems.models import Problem

    kits = OlympiadVariantItem.objects.filter(
        problem=OuterRef('pk'), quality=OlympiadVariantItem.Quality.CLEAN, excluded=False, absent_in_last_import=False,
        variant__visibility=OlympiadVariant.Visibility.PUBLISHED)
    return (Problem.objects.filter(needs_quality_review=False, content_status=Problem.ContentStatus.OK, solution_needs_review=False)
            .exclude(status=Problem.Status.HIDDEN).exclude(problem_type__in=problem_types.TEST_TYPE_VALUES).exclude(pk__in=SHIFTED)
            .filter(Q(status=Problem.Status.PUBLISHED, hidden_pending_review=False) | Exists(kits))
            .annotate(_len=Length('solution')).filter(_len__gte=SOLUTION_MIN))


def _common(count, total):
    return total >= 100 and count > COMMON * total


def _build():
    """{корень: (номера, частоты)}, длины и id задач."""
    ids, sizes, post, told, near = array('l'), array('H'), {}, [], {}
    fields = ('pk', 'title', 'statement', 'solution') + (('embedding',) if meaning.enabled() else ())
    rows = _pool().prefetch_related('topics', 'parts').only(*fields)
    for n, p in enumerate(rows.order_by('pk').iterator(chunk_size=500)):
        statement = library.roots('%s %s' % (p.statement or '', ' '.join(x.statement or '' for x in p.parts.all())))
        counts = {}
        for words, weight in ((statement, 2), (library.roots(p.title or ''), 2),
                              (library.roots(' '.join(t.name for t in p.topics.all())), 4),
                              (library.roots((p.solution or '')[:4000]), 1)):
            for r in words:
                counts[r] = counts.get(r, 0) + weight
        for r, tf in counts.items():
            docs, tfs = post.setdefault(r, (array('i'), array('H')))
            docs.append(n)
            tfs.append(min(tf, 60000))
        ids.append(p.pk)
        sizes.append(min(sum(counts.values()), 60000))
        told.append(set(statement))
        vector = meaning.stored(p.embedding) if meaning.enabled() else None
        if vector is not None:
            near[n] = vector
    # Частых слов в запросе не будет, поэтому и в условии их не считаем: иначе короткая задача сама себя не узнаёт.
    common = {r for r, (docs, _) in post.items() if _common(len(docs), len(ids))}
    own = array('H', (min(len(words - common), 60000) for words in told))
    # Матрица только тех, у кого вектор есть: места в ней и номера задач идут рядом.
    return {'near': (list(near), np.stack(list(near.values()))) if near else None, 'ids': ids, 'sizes': sizes, 'own': own, 'post': post, 'average': sum(sizes) / len(sizes) if sizes else 1}


def _refresh():
    try:
        started = time.monotonic()
        index = _build()
        _STATE.update(index=index, built=time.monotonic())
        logger.info('assistant: указатель решений готов, задач %d, секунд %.1f', len(index['ids']), time.monotonic() - started)
    except Exception:
        logger.exception('assistant: указатель решений не построился')
        _STATE['built'] = time.monotonic()        # следующая попытка по сроку, а не на каждый вопрос
    finally:
        _STATE['busy'] = False


def _background():
    try:
        _refresh()
    finally:
        connection.close()


def index(wait=False):
    """Готовый указатель или None, пока он строится. `wait` строит сразу: для тестов и замеров."""
    if wait:
        _refresh()
        return _STATE['index']
    if not _STATE['built'] or time.monotonic() - _STATE['built'] > REFRESH_SECONDS:
        with _LOCK:
            start, _STATE['busy'] = not _STATE['busy'], True
        if start:
            threading.Thread(target=_background, name='assistant-analogues', daemon=True).start()
    return _STATE['index']


def _search(text, limit, vector=None):
    """[(id, та же ли это задача)] от ближней: по словам и по смыслу вместе."""
    idx = index()
    if not idx or not idx['ids']:
        return []
    words = _by_words(idx, text, limit)
    same = {pk for _, pk, mine in words if mine}
    if not idx['near']:
        return [(pk, pk in same) for _, pk, _ in words]
    if vector is None:
        vector = meaning.query(text)
    order = meaning.blend([pk for _, pk, _ in words], _by_meaning(idx, vector, limit))
    return [(pk, pk in same) for pk in order[:limit]]


def _by_meaning(idx, vector, limit):
    if vector is None:
        return []
    places, matrix = idx['near']
    near = matrix @ vector
    least = meaning.floor('problem')
    return [idx['ids'][places[n]] for n in np.argsort(-near)[:limit] if near[n] >= least]


def _by_words(idx, text, limit):
    """[(доля совпавшего веса, id, та же ли это задача)] по убыванию BM25."""
    total, average, post = len(idx['ids']), idx['average'], idx['post']
    said = list(dict.fromkeys(library.roots(text)))
    known = [(math.log(1 + (total - len(post[r][0]) + 0.5) / (len(post[r][0]) + 0.5)), r) for r in said
             if r in post and not _common(len(post[r][0]), total)]
    known.sort(reverse=True)
    # Самые редкие слова условия это имена и предметы сюжета, но по ним же узнаётся та же задача: берём и их, и остальные.
    known = known[:QUERY_ROOTS]
    if len(known) < 3:
        return []
    weight, score, seen = sum(w for w, _ in known), {}, {}
    for idf, r in known:
        docs, tfs = post[r]
        for n, tf in zip(docs, tfs):
            score[n] = score.get(n, 0) + idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * idx['sizes'][n] / average))
            seen[n] = seen.get(n, 0) + 1
    best = sorted(score, key=lambda n: (-score[n], n))[:limit]
    out = []
    for n in best:
        near = sum(w for w, r in known if _has(post[r][0], n)) / weight
        same = near >= SAME and seen[n] >= SAME * max(1, min(idx['own'][n], QUERY_ROOTS))
        if near >= NEAR:
            out.append((near, idx['ids'][n], same))
    return out


def _has(docs, n):
    """Есть ли номер в списке: номера идут по возрастанию."""
    at = bisect_left(docs, n)
    return at < len(docs) and docs[at] == n


def _whole(problem):
    """Условие вместе с пунктами."""
    return '\n'.join([problem.statement or ''] + ['%s) %s' % (p.label, p.statement) for p in problem.parts.all()])


#: Дальше идёт работа ученика, её числа к условию не относятся.
_WORK = re.compile(r'\b(?:мо[йеёя]\w*\s+(?:решени|ответ|ход)|реша[лю]|решени[ея]\s*:|ответ\w*\s*:|получил\w*|у меня (?:вышло|получ))', re.I)
_LABEL = re.compile(r'^\s*(?:\d{1,2}|[а-яa-z])\s*\)\s*', re.I | re.M)


#: Ограничения словами: число в условии то же, а ответ у целого выпуска другой.
_LIMITS = re.compile(r'\bцел(?=ы[йемх]|ое|ого|ой|ую|очисл)|\bнедели\w|\bпоштучн|\bштучн|\bделим|\bдробн|\bнатуральн|\bкратн', re.I)


def _limits(text):
    return {m.lower() for m in _LIMITS.findall(text)}


def _numbers_match(problem, text):
    """Те же числа в том же порядке и ни одного лишнего: переставили числа или добавили ограничение, ответ уже другой.

    Ошибиться в эту сторону дёшево: помощник решит задачу сам. В другую сторону он сверял бы работу с чужим ответом."""
    ours, theirs = (_LABEL.sub('', part) for part in (_whole(problem), _WORK.split(text, maxsplit=1)[0]))
    return guard.sequence(ours) == guard.sequence(theirs) and _limits(ours) == _limits(theirs)


def _twins(a, b):
    a, b = set(library.roots(_whole(a))), set(library.roots(_whole(b)))
    return len(a & b) >= TWINS * max(1, len(a | b))


def find(text, problem=None, limit=LIMIT, skip=lambda p: False):
    """[(задача, та же ли это задача)]: решённые задачи, близкие к открытой `problem` или к условию `text`."""
    found = []
    if problem is not None:
        rows = _pool().filter(pk__in=problem.similar_problems.values('pk')).exclude(pk=problem.pk)
        found = [(p, False) for p in rows.prefetch_related('topics', 'parts')[:limit * 3]]
        text = '%s %s' % (problem.title or '', _whole(problem))
    if len(found) < limit * 3:
        mine = meaning.stored(problem.embedding) if problem is not None and meaning.enabled() else None
        got = [(pk, same) for pk, same in _search(text, limit * 6, mine) if problem is None or pk != problem.pk]
        rows = _pool().prefetch_related('topics', 'parts').in_bulk([pk for pk, _ in got])
        have = {p.pk for p, _ in found}
        near = [(rows[pk], same and problem is None) for pk, same in got if pk in rows and pk not in have]
        # Домашку узнаём мягче, чем эталон: с добавленным числом или решением рядом она всё равно домашка.
        if any(same and skip(p) and guard.numbers(_whole(p)) <= guard.numbers(text) for p, same in near):
            return []                          # копии и варианты её решения тоже не даём
        found += [(p, same and _numbers_match(p, text)) for p, same in near]
    out = []
    for p, same in sorted(found, key=lambda x: not x[1]):      # та же задача первой, остальные по близости
        if not skip(p) and len(out) < limit and not any(_twins(p, q) for q, _ in out):
            out.append((p, same))
    return out


def payload(problem):
    """Условие и авторское решение; критерии жюри, если они есть, отдельным полем: по ним видно, что в решении обязательно."""
    from olympiads.criteria import split_solution

    body, criteria = split_solution(problem.solution)
    out = {'statement': _whole(problem)[:STATEMENT_MAX], 'solution': (body or problem.solution or '')[:SOLUTION_MAX]}
    if body and criteria:
        out['jury_criteria'] = criteria[:CRITERIA_MAX]
    return out


def origin(problem):
    """Откуда задача, если она из комплекта олимпиады."""
    item = problem.olympiad_items.select_related('variant__olympiad').first()
    return str(item.variant)[:120] if item else ''
