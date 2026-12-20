"""Что сервер разрешает модели: методические карточки, задачи банка, действия.

Источники контекста (00-START, раздел 6) разведены:
* карточки приёмов — из папки `ASSISTANT_KNOWLEDGE_DIR` (вне репозитория);
* задачи банка — только видимые в каталоге (`base_queryset('catalog')`);
* действия — адреса, которые сервер сам построил и может открыть.

Модель получает идентификаторы и короткие фрагменты, а отвечает списком
`evidence_ids` и `action_ids` из присланного: чужой идентификатор сервер
выбрасывает. Для намёка из карточки уходит только вопрос-ориентир и
проверка применимости, без самого приёма до конца.
"""
import json
import logging
import os
import re

from django.conf import settings
from django.urls import reverse

logger = logging.getLogger(__name__)

_CACHE = {}
#: Слова, которые не говорят о теме задачи.
_STOP = {'найди', 'подбери', 'покажи', 'задачи', 'задачу', 'задач', 'похожие', 'похожую',
         'решения', 'решение', 'открой', 'старого', 'плана', 'номер', 'следующий', 'подготовк',
         'готовлюсь', 'класс', 'классе', 'неделю', 'недели', 'месяц', 'часов', 'часа', 'сложност',
         'возрастающей', 'только', 'чтобы', 'пожалуйста', 'сегодня', 'хочу', 'мне', 'дай',
         'план', 'подготовки', 'подготовиться', 'региону', 'регион', 'всош', 'мош'}


def enabled():
    return bool(getattr(settings, 'ASSISTANT_RETRIEVAL', False))


def _jsonl(name):
    folder = getattr(settings, 'ASSISTANT_KNOWLEDGE_DIR', '') or ''
    path = os.path.join(folder, name) if folder else ''
    if not path or not os.path.isfile(path):
        return []
    stamp = os.path.getmtime(path)
    hit = _CACHE.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    rows = []
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                logger.warning('assistant: битая строка в %s', name)
    _CACHE[path] = (stamp, rows)
    return rows


def methods_for(text, mode, limit=2):
    """Карточки приёмов, чьи сигналы встретились в условии или реплике."""
    out = []
    for card in _jsonl('methods.jsonl'):
        signals = card.get('signals') or ''
        try:
            if not signals or not re.search(signals, text or '', re.I):
                continue
        except re.error:
            continue
        if mode == 'hint':
            # Намёк: ориентир и граница применимости, а не готовый приём.
            body = {'probe': card.get('probe', ''), 'watch': card.get('error', '')}
        else:
            body = {k: card.get(k, '') for k in ('probe', 'method', 'proof', 'error')}
        out.append({'id': 'm:%s' % card.get('id'), 'kind': 'method', 'title': card.get('title', ''),
                    **body})
        if len(out) >= limit:
            break
    return out


def lore_cards(text, limit=2):
    """Карточки справочника: где проверять факт. Даты из них не утверждаем."""
    out = []
    words = {w.lower() for w in re.findall(r'[а-яёa-z]{3,}', text or '', re.I)}
    for card in _jsonl('lore.jsonl'):
        tags = set((card.get('tags') or '').lower().split())
        if tags & words and str(card.get('url', '')).startswith('https://'):
            out.append({'id': 'l:%s' % card.get('id'), 'kind': 'lore', 'title': card.get('title', ''),
                        'claim': card.get('claim', ''), 'url': card['url'],
                        'checked': card.get('checked')})
        if len(out) >= limit:
            break
    return out


def stems(text, limit=5):
    words = [w.lower() for w in re.findall(r'[а-яёa-z]{4,}', text or '', re.I)
             if w.lower() not in _STOP]
    return [w[:5] for w in words if w[:5] not in _STOP][:limit]


def bank_tasks(text, exclude=(), limit=3, extra_stems=()):
    """1–3 видимые задачи каталога по корням слов: (задача, почему подходит)."""
    from django.db.models import Q

    from catalog.filters import base_queryset

    roots = list(dict.fromkeys(list(extra_stems) + stems(text)))
    if not roots:
        return []
    cond = Q()
    for root in roots:
        # SQLite сравнивает кириллицу без учёта регистра только для ASCII.
        for variant in {root, root.capitalize()}:
            cond |= Q(statement__icontains=variant) | Q(topics__name__icontains=variant) | \
                Q(title__icontains=variant)
    qs = base_queryset('catalog').filter(cond).exclude(pk__in=list(exclude)).distinct()
    out = []
    for p in qs.order_by('pk')[:limit]:
        body = ' '.join([p.title or '', p.statement or '']).lower()
        why = [r for r in roots if r in body]
        out.append((p, why))
    return out


def task_card(problem, why=()):
    title = (problem.title or '').strip() or (problem.statement or '').strip()[:60]
    return {'id': 'p:%d' % problem.pk, 'kind': 'task', 'title': title,
            'start': (problem.statement or '').strip()[:160],
            'why': 'совпали слова: %s' % ', '.join(why) if why else ''}


def task_action(problem, label=None):
    title = (problem.title or '').strip() or (problem.statement or '').strip()[:60]
    return {'id': 'p%d' % problem.pk, 'label': label or title, 'problem_id': problem.pk,
            'href': reverse('catalog:problem_detail', args=[problem.pk])}


def gather(mode, text, problem=None, own_task=''):
    """Разрешённые модели фрагменты и действия под этот режим и эту реплику."""
    if not enabled():
        return [], []
    subject = ' '.join(x for x in [text, own_task, getattr(problem, 'statement', '') or ''] if x)
    evidence, actions = [], []
    if mode in ('hint', 'explain', 'solve', 'check', 'dispute', 'plan'):
        evidence += methods_for(subject, mode)
    if mode == 'plan':
        evidence += lore_cards(text)
    if mode in ('plan', 'explain', 'solve', 'check'):
        exclude = [problem.pk] if problem is not None else []
        for p, why in bank_tasks(text if mode == 'plan' else subject, exclude=exclude):
            evidence.append(task_card(p, why))
            actions.append(task_action(p))
    actions.append({'id': 'map', 'label': 'Карта тем', 'href': reverse('catalog:topic_map')})
    return evidence, actions


def for_model(evidence, actions):
    """Что из этого видит модель: без адресов (ссылки строит только сервер)."""
    return ([{k: v for k, v in e.items() if k != 'url'} for e in evidence],
            [{'id': a['id'], 'label': a['label']} for a in actions])


def chosen(data, evidence, actions):
    """Идентификаторы из ответа модели → только присланные сервером."""
    ev_ids = {e['id'] for e in evidence}
    act = {a['id']: a for a in actions}
    used = [i for i in (data.get('evidence_ids') or []) if isinstance(i, str) and i in ev_ids]
    picked = [act[i] for i in (data.get('action_ids') or []) if isinstance(i, str) and i in act][:3]
    return used, picked
