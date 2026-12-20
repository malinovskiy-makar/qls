"""Ответы сервера без модели: справка по олимпиадам, поиск задач, выбор варианта.

Только то, что уже проверено и лежит в базе сайта: события и этапы
олимпиад (`olympiads`), видимые задачи каталога. Ни дат, ни ссылок из
памяти модели. Нет проверенного факта — честно говорим, где смотреть.
"""
import re

from django.urls import reverse

#: Как ученики называют олимпиады → слаг в базе.
ALIASES = (
    ('vseros', r'всош|всерос|всероссийск'),
    ('mosh', r'\bмош\b|московск\w+ олимпиад'),
    ('vp', r'\bвп\b|высш\w+ проб'),
)
#: Как называют этапы → код этапа.
STAGES = (
    ('sch', r'школьн'), ('mun', r'муниципал|\bмун\b'), ('reg', r'регион|\bрег\b'),
    ('final', r'заключит|\bзакл\w*|финал'), ('qual', r'отбор|квалиф'),
)
STATUS_WORDS = {'confirmed': 'дата подтверждена', 'approx_last_year':
                'ориентировочно, по прошлому году', 'awaiting': 'ждём объявления'}
SNIPPET = 90


def _olympiad(message):
    from olympiads.models import Olympiad

    for slug, rx in ALIASES:
        if re.search(rx, message, re.I):
            return Olympiad.objects.filter(slug=slug, is_published=True,
                                           is_placeholder=False).first()
    return None


def _source(src):
    if src is None:
        return None
    checked = src.verified_at or (src.fetched_at.date() if src.fetched_at else None)
    return {'id': 'src%d' % src.pk, 'title': src.title or src.publisher or src.url,
            'url': src.url, 'checked_at': checked.isoformat() if checked else None,
            'status': 'проверено человеком' if src.verified_at else 'не сверено человеком'}


def lore(message):
    """Справка по олимпиаде: {reply, sources, actions}. Без модели."""
    olympiad = _olympiad(message)
    if olympiad is None:
        return {'reply': 'Про какую олимпиаду вопрос: ВсОШ, МОШ или «Высшая проба»? '
                         'И какой этап?', 'sources': [], 'actions': []}
    stage_code = next((code for code, rx in STAGES if re.search(rx, message, re.I)), None)
    events = olympiad.events.select_related('stage', 'source').order_by('-academic_year',
                                                                       'date_start')
    if stage_code:
        events = events.filter(stage__code=stage_code)
    event = events.filter(kind='stage').first() or events.first()
    detail = reverse('olympiads:detail', args=[olympiad.slug])
    actions = [{'id': 'olympiad', 'label': 'Страница олимпиады', 'href': detail}]
    if event is None:
        sources = [_source(olympiad.source)] if olympiad.source_id else []
        return {'reply': 'Проверенной даты по %s на сайте пока нет. Смотри официальный сайт '
                         'организатора; когда дату сверим, она появится на странице олимпиады.'
                         % olympiad.name_short,
                'sources': [s for s in sources if s], 'actions': actions}
    stage = event.stage.name if event.stage_id else event.get_kind_display()
    if event.date_start:
        when = event.date_start.strftime('%d.%m.%Y')
        if event.date_end and event.date_end != event.date_start:
            when += '–' + event.date_end.strftime('%d.%m.%Y')
    else:
        when = event.approx_text or 'дата не объявлена'
    reply = '%s, %s, %s: %s (%s).' % (olympiad.name_short, event.academic_year, stage.lower(),
                                     when, STATUS_WORDS.get(event.date_status, 'статус не указан'))
    if event.region:
        reply += ' Регион: %s.' % event.region
    if event.stage_id and event.stage.how_to_qualify:
        reply += ' Как попасть: ' + event.stage.how_to_qualify.split('. ')[0].rstrip('.') + '.'
    sources = [s for s in [_source(event.source or olympiad.source)] if s]
    if not sources:
        reply += ' Источник на сайте не указан: сверь с официальным сайтом перед решением.'
    return {'reply': reply, 'sources': sources, 'actions': actions}


# ─── Поиск задач ──────────────────────────────────────────────────────────

_STOP = {'найди', 'подбери', 'покажи', 'задачи', 'задачу', 'задач', 'похожие', 'похожую',
         'решения', 'решение', 'открой', 'старого', 'плана', 'номер', 'следующий'}


def _card(problem):
    title = (problem.title or '').strip() or (problem.statement or '').strip()[:60]
    return {'id': 'p%d' % problem.pk, 'label': title, 'problem_id': problem.pk,
            'href': reverse('catalog:problem_detail', args=[problem.pk])}


def find(message, current=None, limit=3):
    """Задачи из живой выдачи каталога: точный номер или слова запроса."""
    from django.db.models import Q

    from catalog.filters import base_queryset

    qs = base_queryset('catalog')
    number = re.search(r'(?:№|номер|задач\w*|открой)\s*(\d{1,6})\b', message, re.I)
    if number:
        pk = int(number.group(1))
        hit = qs.filter(pk=pk).first()
        if hit is not None:
            return {'reply': 'Задача %d открыта в каталоге.' % pk, 'actions': [_card(hit)],
                    'sources': []}
        missing = 'Задачи %d в каталоге сейчас нет: её сняли или номер из старого плана. ' % pk
    else:
        missing = ''
    words = [w.lower() for w in re.findall(r'[а-яёa-z]{4,}', message, re.I)
             if w.lower() not in _STOP]
    stems = [w[:5] for w in words][:5]
    if current is not None:
        qs = qs.exclude(pk=current.pk)
        if not stems:
            similar = list(current.similar_problems.filter(pk__in=qs.values('pk'))[:limit])
            if similar:
                return {'reply': missing + 'Похожие по идее:', 'actions': [_card(p) for p in similar],
                        'sources': []}
            stems = [w.lower()[:5] for w in re.findall(r'[а-яё]{6,}', current.statement or '')][:3]
    if not stems:
        return {'reply': missing + 'Какую идею или тему ищем?', 'actions': [], 'sources': []}
    cond = Q()
    for stem in stems:
        cond |= Q(statement__icontains=stem) | Q(topics__name__icontains=stem)
    found = list(qs.filter(cond).distinct().order_by('pk')[:limit])
    if not found:
        return {'reply': missing + 'В каталоге по этим словам ничего не нашёл. '
                         'Опиши идею иначе или выбери тему на карте тем.',
                'actions': [{'id': 'map', 'label': 'Карта тем',
                             'href': reverse('catalog:topic_map')}], 'sources': []}
    return {'reply': missing + 'Вот что нашёл в каталоге:', 'actions': [_card(p) for p in found],
            'sources': []}


# ─── Варианты одного номера (МОШ) ─────────────────────────────────────────

def _difference(texts):
    """Первое место, где тексты расходятся, — по нему ученик узнаёт свой вариант."""
    first = texts[0]
    i = 0
    while i < len(first) and all(len(t) > i and t[i] == first[i] for t in texts):
        i += 1
    start = max(0, first.rfind(' ', 0, max(0, i - 15)) + 1)
    return [t[start:start + 60].strip() for t in texts]


def variant_choices(message):
    """«МОШ 2026 отбор 9 №9» → варианты задания, если их больше одного.

    Возвращает None, если номер не распознан, или {reply, actions}: начало
    условия и место различия у каждого варианта, выбор — только явный.
    Оценивать до выбора нельзя, и первый вариант по умолчанию не берётся.
    """
    from catalog.filters import base_queryset
    from olympiads.models import OlympiadVariantItem

    olympiad = _olympiad(message)
    m_num = re.search(r'№\s*(\d{1,3})', message)
    m_grade = re.search(r'\b(\d{1,2})\s*(?:кл\w*)?\s*№', message)
    if olympiad is None or not m_num:
        return None
    items = OlympiadVariantItem.objects.filter(
        variant__olympiad=olympiad, variant__is_placeholder=False, number=m_num.group(1),
        problem__in=base_queryset('catalog')).select_related('variant', 'problem')
    m_year = re.search(r'\b(20\d\d)\b', message)
    if m_year:
        items = items.filter(variant__year=int(m_year.group(1)))
    if m_grade:
        items = items.filter(variant__grade=int(m_grade.group(1)))
    items = list(items.order_by('task_variant', 'pk')[:6])
    if len({i.problem_id for i in items}) < 2:
        return None
    texts = [(i.problem.statement or '').strip() for i in items]
    diffs = _difference(texts)
    lines, actions = [], []
    for n, (item, text, diff) in enumerate(zip(items, texts, diffs), 1):
        label = item.task_variant or str(n)
        lines.append('Вариант %s: «%s…» (отличается: «%s»)' % (label, text[:SNIPPET], diff))
        actions.append({'id': 'v%d' % item.problem_id, 'label': 'Мой вариант %s' % label,
                        'problem_id': item.problem_id,
                        'href': reverse('catalog:problem_detail', args=[item.problem_id])})
    return {'reply': 'У этого номера несколько вариантов. Выбери свой, оценивать до выбора '
                     'не буду.\n' + '\n'.join(lines), 'actions': actions, 'sources': []}
