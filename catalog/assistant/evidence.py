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


def status(folder=None):
    """Готовность папки знаний: версия, число записей, пробная выдача (R9, 01-INTEGRATE).

    Пустая или отсутствующая папка — `ready: False`, а не тихий успех без карточек.
    """
    import hashlib

    folder = folder if folder is not None else (getattr(settings, 'ASSISTANT_KNOWLEDGE_DIR', '') or '')
    names = ('methods.jsonl', 'lore.jsonl', 'glossary.tsv')
    digest, counts = hashlib.sha256(), {}
    for name in names:
        path = os.path.join(folder, name) if folder else ''
        if path and os.path.isfile(path):
            with open(path, 'rb') as fh:
                raw = fh.read()
            digest.update(name.encode() + b'\0' + raw)
            counts[name] = sum(1 for line in raw.decode('utf-8').splitlines() if line.strip())
            if name.endswith('.tsv'):
                counts[name] = max(0, counts[name] - 1)  # шапка
        else:
            counts[name] = 0
    return {'folder': folder, 'retrieval': enabled(), 'counts': counts,
            'version': digest.hexdigest()[:12] if any(counts.values()) else '',
            'ready': enabled() and counts['methods.jsonl'] > 0}


def _span(signals, text):
    """Самое длинное совпадение сигнала в тексте: мера специфичности карточки."""
    return max((len(m.group(0)) for m in re.finditer(signals, text, re.I)), default=0)


def methods_for(text, mode, limit=2, message='', tag_ids=()):
    """Карточки приёмов, чьи сигналы встретились в реплике или условии.

    Сначала карточки по словам самого ученика: его вопрос указывает на нужный
    приём точнее условия, где упомянуто всё подряд («предельные издержки» есть
    почти в каждой задаче про монополию). Потом — по условию. Внутри каждой
    группы вперёд идут карточки с тегом задачи (`tag_ids`): тег только
    упорядочивает найденное по сигналам, сам карточку не добавляет (R9).
    """
    by_message, by_text = [], []
    for card in _jsonl('methods.jsonl'):
        signals = card.get('signals') or ''
        try:
            if not signals:
                continue
            hit = re.search(signals, message, re.I) if message else None
            if hit:
                by_message.append((card, _span(signals, message)))
            elif re.search(signals, text or '', re.I):
                by_text.append((card, _span(signals, text or '')))
        except re.error:
            continue
    tags = {int(t) for t in tag_ids or ()}

    def tagged_first(found):
        # Сначала тег задачи, потом специфичность сигнала: длинное совпадение («сдвиг
        # кривой спроса второй группы») важнее короткого общего слова («почему», «ВВП»).
        # Последний ключ — id: порядок строк в файле выдачу не решает (R10-мост).
        return [c for c, _ in sorted(found, key=lambda cs: (
            bool(tags) and cs[0].get('tag_id') not in tags, -cs[1], str(cs[0].get('id'))))]

    out = []
    for card in (tagged_first(by_message) + tagged_first(by_text))[:limit]:
        if mode == 'hint':
            # Намёк: ориентир и граница применимости, а не готовый приём.
            body = {'probe': card.get('probe', ''), 'watch': card.get('error', '')}
        else:
            body = {k: card.get(k, '') for k in ('probe', 'method', 'proof', 'error')}
        out.append({'id': 'm:%s' % card.get('id'), 'kind': 'method', 'title': card.get('title', ''),
                    **body})
    return out


#: Слова тегов, которые встречаются почти везде и сами по себе карточку не выбирают.
_GENERIC_TAGS = {'экономика', 'подготовка', 'олимпиады', 'когда', 'дата', 'правила', 'курс'}


OLYMPIAD_TAGS = {'всош': 'vseros', 'всерос': 'vseros', 'мош': 'mosh', 'вп': 'vp', 'вышка': 'vp',
                 'высшая': 'vp'}


def _same(word, tag):
    """Слово реплики и тег — одно слово с точностью до окончания: «апелляцию» и «апелляция»."""
    if word == tag:
        return True
    if len(tag) < 5 or len(word) < 5 or tag.isdigit() or word.isdigit():
        return False
    k = min(len(tag), len(word), 7) - 1
    return word[:k] == tag[:k]


#: Время года школы или смены: «весенняя школа» не равна летней.
_SEASON_WORDS = (('весна', r'весенн|весн[аеуы]\b'), ('лето', r'летн|\bлэш\b|летом|\bлето\b'),
                 ('осень', r'осенн|осенью'), ('зима', r'зимн|зимой'))


def _seasons(text):
    return {name for name, rx in _SEASON_WORDS if re.search(rx, text or '', re.I)}


def lore_cards(text, limit=2):
    """Карточки справочника: где проверять факт. Даты из них не утверждаем.

    Выбор по совпавшим тегам: редкий тег (олмат, лэш, econ) весит больше
    частого (вп, всош), общие слова вроде «экономика» карточку не выбирают.
    """
    words = {w.lower() for w in re.findall(r'[а-яёa-z0-9]+', text or '', re.I)}
    cards = [c for c in _jsonl('lore.jsonl') if str(c.get('url', '')).startswith('https://')
             and c.get('mode') != 'disabled']
    freq = {}
    for card in cards:
        for tag in set((card.get('tags') or '').lower().split()):
            freq[tag] = freq.get(tag, 0) + 1
    named = {OLYMPIAD_TAGS[w] for w in words if w in OLYMPIAD_TAGS}
    # «Регистрация» — не региональный этап (ревью 20.12.2026): «рег» без «истр».
    if not named and re.search(r'\bрег(?!истр)\w*|муниц', text or '', re.I):
        named = {'vseros'}
    asked_season = _seasons(text)
    scored = []
    for n, card in enumerate(cards):
        tags = set((card.get('tags') or '').lower().split()) - _GENERIC_TAGS
        own = {OLYMPIAD_TAGS[t] for t in tags if t in OLYMPIAD_TAGS}
        # Спросили про ВсОШ — карточки МОШ и ВП не подмешиваем.
        if named and own and not own & named:
            continue
        # Спросили про весеннюю школу — летние (ЛЭШ, летняя школа Олмат) не подмешиваем.
        card_season = _seasons(' '.join([card.get('title') or '', card.get('tags') or '']))
        if asked_season and card_season and not asked_season & card_season:
            continue
        hit = {t for t in tags if any(_same(w, t) for w in words)}
        if not hit:
            continue
        score = sum(1.0 / freq.get(t, 1) for t in hit)
        scored.append((-score, n, card))
    out = []
    top = -sorted(scored)[0][0] if scored else 0
    for neg, _, card in sorted(scored)[:limit]:
        if -neg < top * 0.6:
            break
        out.append({'id': 'l:%s' % card.get('id'), 'kind': 'lore', 'title': card.get('title', ''),
                    'claim': card.get('claim', ''), 'url': card['url'],
                    'checked': card.get('checked')})
    return out


def _lore_line(card):
    """Строка справки для ученика. Текст карточки (`claim`) написан для помощника и
    бывает служебным («не копировать рекламный тон»), поэтому ученику — название,
    ссылка и что с ней делать. Исключение — прошлый сезон с числами: это факт с пометкой.
    """
    mode, claim = card.get('mode') or 'discovery_only', (card.get('claim') or '').rstrip('. ')
    if mode == 'refresh_before_claim':
        return '%s: даты и правила этого сезона сверь по ссылке, у меня их проверенных нет.' % (
            card['title'])
    if mode == 'historical' and re.search(r'\d', claim):
        return '%s (прошлый сезон): %s. Новое уточни по ссылке.' % (card['title'], claim)
    return '%s: смотри по ссылке ниже.' % card['title']


DEFINE = re.compile(r'что (?:это|такое|значит|означает)|это что|расшифр|кто так\w* ', re.I)


def glossary(text):
    """Сленг олимпиадников из словаря: [{term, meaning, note}] по словам реплики."""
    path_rows = _tsv('glossary.tsv')
    words = {w.lower() for w in re.findall(r'[а-яёa-z0-9]+', text or '', re.I)}
    out = []
    for row in path_rows:
        aliases = [a.strip().lower() for a in (row.get('aliases') or '').split(',') if a.strip()]
        hit = next((a for a in aliases if a in words), None)
        if hit and re.search(r'(?<![а-яёa-z])%s\s+[a-zа-яё]?\d' % re.escape(hit), text or '', re.I):
            # «Вариант B1 у меня в МОШ» — номер бланка, а не слово из словаря (ревью 20.12.2026).
            continue
        if hit:
            out.append({'id': 'g:%s' % aliases[0], 'kind': 'glossary', 'term': hit,
                        'meaning': row.get('meaning', ''), 'note': row.get('response', '')})
    return out[:4]


def _tsv(name):
    folder = getattr(settings, 'ASSISTANT_KNOWLEDGE_DIR', '') or ''
    path = os.path.join(folder, name) if folder else ''
    if not path or not os.path.isfile(path):
        return []
    stamp = os.path.getmtime(path)
    hit = _CACHE.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    with open(path, encoding='utf-8') as fh:
        lines = [line.rstrip('\n').split('\t') for line in fh if line.strip()]
    head, rows = (lines[0], lines[1:]) if lines else ([], [])
    rows = [dict(zip(head, r)) for r in rows]
    _CACHE[path] = (stamp, rows)
    return rows


def define_lines(text):
    """«ПВГ и закл что это?» → строки расшифровки из словаря; без вопроса «что это» — []."""
    lines = []
    if DEFINE.search(text or ''):
        for g in glossary(text):
            term = g['term'].upper() if len(g['term']) <= 4 else g['term']
            meaning = g['meaning'].rstrip('.')
            lines.append('%s: %s%s' % (term, meaning, '' if meaning[-1:] in '!?' else '.'))
    return lines


def lore_reply(text):
    """Ответ справки по карточкам, когда в базе олимпиад факта нет: что и где проверять.

    Вопрос «что это» про сленг («ПВГ и закл что это?») сначала получает
    расшифровку из словаря, потом — где читать подробнее.
    """
    lines = define_lines(text)
    raw = {'l:%s' % c.get('id'): c for c in _jsonl('lore.jsonl')}
    cards = lore_cards(text, limit=2)
    if not cards and not lines:
        return None
    lines += [_lore_line(dict(raw[c['id']], title=c['title'])) for c in cards]
    sources = [{'id': c['id'], 'title': c['title'], 'url': c['url'], 'checked_at': c['checked'],
                'status': 'справочник, проверено %s' % c['checked'] if c['checked'] else 'справочник'}
               for c in cards]
    return {'reply': '\n'.join(lines), 'sources': sources, 'actions': []}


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


def _tag_ids(problem):
    """Канонические теги задачи: по ним карточки с tag_id идут вперёд."""
    if problem is None or not getattr(problem, 'pk', None):
        return ()
    return tuple(problem.tags.filter(kind='canonical').values_list('pk', flat=True))


def gather(mode, text, problem=None, own_task='', user=None, topics=None):
    """Разрешённые модели фрагменты и действия под этот режим и эту реплику."""
    if not enabled():
        return [], []
    subject = ' '.join(x for x in [own_task, getattr(problem, 'statement', '') or ''] if x)
    evidence, actions = [], []
    if mode in ('hint', 'explain', 'solve', 'check', 'dispute', 'plan'):
        evidence += methods_for(subject, mode, limit=2 if mode == 'hint' else 3, message=text,
                                tag_ids=_tag_ids(problem))
    evidence += glossary(text)
    if mode == 'plan':
        from catalog.assistant import finder
        evidence += lore_cards(text)
        found, minutes, why = finder.plan_set(text, user=user, topics=topics)
        for p in found:
            card = task_card(p, ())
            card['minutes'] = finder.MINUTES.get(p.difficulty, 15)
            card['why'] = why
            evidence.append(card)
            actions.append(finder.action(p))
        if found:
            evidence.append({'id': 'budget', 'kind': 'time', 'title': 'Время ученика',
                             'minutes': minutes})
    elif mode == 'olympiad':
        evidence += lore_cards(text, limit=3)
    elif mode in ('explain', 'solve'):
        # В проверке чужие задачи модели не нужны: в C26 и C33 к проверке равновесия
        # прикладывались задачи про сложение спроса по слову «спрос» (R8).
        exclude = [problem.pk] if problem is not None else []
        for p, why in bank_tasks(' '.join([text, subject]), exclude=exclude):
            evidence.append(task_card(p, why))
            actions.append(task_action(p))
    actions.append({'id': 'map', 'label': 'Карта тем', 'href': reverse('catalog:topic_map')})
    return evidence, actions


def for_model(evidence, actions):
    """Что из этого видит модель: без адресов (ссылки строит только сервер)."""
    return ([{k: v for k, v in e.items() if k != 'url'} for e in evidence],
            [{'id': a['id'], 'label': a['label']} for a in actions])


#: Служебные номера, которые модель иногда пишет в текст: «p:14», «p10», «m:M05», «M02».
#: Без двоеточия — только от двух цифр: «p1», «p2» — это цены, а M0–M2 — денежные агрегаты.
_INTERNAL = re.compile(r'(?<![\w:/])(?:[pmlg]:[\w-]+|p\d{2,}|M\d{2,})(?![\w-])')


_MODE_TALK = re.compile(
    r'[^.!?\n]*\bрежим\w*\s+(?:\w+\s+){0,2}?(?:concept|hint|check|dispute|explain|solve|plan|'
    r'olympiad|support|next|review|rubric)\b[^.!?\n]*[.!?]?\s*', re.I)


def humanize(reply, evidence, actions):
    """Номера карточек и задач в тексте ученику — словами: «p:14» → «название».

    Ученик видит кнопки с названиями; номер в тексте выглядит как мусор, а номер
    карточки метода раскрывает устройство закрытого справочника."""
    names = {}
    for e in evidence:
        title = (e.get('title') or e.get('term') or '').strip()
        if title:
            names[e['id']] = title
            if e['id'].startswith('m:'):
                names[e['id'][2:]] = title
    for a in actions:
        if a.get('label'):
            names.setdefault(a['id'], a['label'].strip())
    for e_id, title in list(names.items()):
        if e_id.startswith('p:'):
            names.setdefault('p' + e_id[2:], title)

    def swap(m):
        title = names.get(m.group(0))
        return '«%s»' % title.strip('«»') if title else m.group(0)

    out = _INTERNAL.sub(swap, reply)
    # «Погоди, режим сейчас concept, отвечу по делу.» — служебная фраза, убираем предложение.
    out = _MODE_TALK.sub('', out).strip()
    # Модель изредка вставляет иероглифы («Да,思路 верный»): в русском тексте им не место.
    out = re.sub(r'[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff]+', '', out)
    # Неизвестный служебный номер в скобках просто убираем; без скобок оставляем,
    # чтобы не ломать фразу (такого номера модель не получала).
    return re.sub(r'\s*\((?:[pmlg]:[\w-]+|p\d{2,}|M\d{2,})\)', '', out)


def chosen(data, evidence, actions):
    """Идентификаторы из ответа модели → только присланные сервером."""
    ev_ids = {e['id'] for e in evidence}
    act = {a['id']: a for a in actions}
    used = [i for i in (data.get('evidence_ids') or []) if isinstance(i, str) and i in ev_ids]
    picked = [act[i] for i in (data.get('action_ids') or []) if isinstance(i, str) and i in act][:6]
    return used, picked
