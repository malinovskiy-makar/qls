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


#: Какое событие спрашивают. Порядок важен: «конец регистрации» раньше «регистрации».
KINDS = (
    ('registration_close', r'(?:конец|окончани|дедлайн|до какого|до когда|закрыва\w*|последн\w+ день)'
                           r'[^.?!]{0,20}регистрац|регистрац\w*[^.?!]{0,15}(?:до|заканчива|закрыва)'),
    ('registration_open', r'(?:начал\w*|открыти\w*|откро\w*|старт\w*)[^.?!]{0,15}регистрац|регистрац'),
    ('results', r'результат|итог|когда объяв|опубликуют'),
)
BENEFIT = re.compile(r'\bбви\b|льгот|поступлен|100 баллов|сто баллов|без экзамен', re.I)
SCHEDULE = re.compile(r'расписани|календар|все даты|какие даты', re.I)


def _when(event):
    """Дата числами: 23.02.2027 или 17.03–24.03.2027; без числа — ориентир словами."""
    if event.date_start:
        when = event.date_start.strftime('%d.%m.%Y')
        if event.date_end and event.date_end != event.date_start:
            when = '%s–%s' % (event.date_start.strftime('%d.%m'), event.date_end.strftime('%d.%m.%Y'))
        return when
    return event.approx_text or 'дата не объявлена'


def _line(olympiad, event):
    stage = event.stage.name if event.stage_id else ''
    what = event.get_kind_display()
    label = ('%s, %s' % (stage, what.lower())) if stage and event.kind != 'stage' else (stage or what)
    text = '%s: %s (%s)' % (label, _when(event), STATUS_WORDS.get(event.date_status, 'статус не указан'))
    if event.region:
        text += ', регион: %s' % event.region
    return text


def _benefits(olympiad, message):
    """Льготы из базы. Дату тура вместо ответа про поступление не даём никогда."""
    rows = list(olympiad.benefits.select_related('program', 'source').order_by(
        '-admission_year', 'program__order')[:40])
    year = re.search(r'\b(20\d\d)\b', message)
    if year:
        rows = [b for b in rows if b.admission_year == int(year.group(1))]
    words = [w.lower() for w in re.findall(r'[а-яёa-z]{3,}', message, re.I)]
    picked = [b for b in rows if any(w in ('%s %s' % (b.program.university_short, b.program.program_name)
                                           ).lower() for w in words)]
    intro = ('Льготу даёт не олимпиада, а вуз по своим правилам приёма. Важны год поступления, '
             'вуз и программа, уровень олимпиады в перечне на этот год и степень диплома '
             '(победитель или призёр), плюс подтверждение ЕГЭ.')
    shown = picked or rows[:3]
    if not shown:
        return {'reply': intro + ' Проверенных записей о льготах %s на сайте пока нет: '
                         'смотри правила приёма вуза за свой год поступления.' % olympiad.name_short,
                'sources': [], 'actions': []}
    lines = []
    for b in shown:
        line = '%s, %s, %d: %s' % (b.program.university_short, b.program.program_name,
                                   b.admission_year, b.gives_label)
        if b.who_gets:
            line += ' (%s)' % b.get_who_gets_display().lower()
        if b.confirm_min_score:
            line += ', ЕГЭ от %d' % b.confirm_min_score
        lines.append(line)
    ask = '' if picked else ' Назови вуз, программу и год поступления, и я сверю именно их.'
    sources = [x for x in {(_source(b.source) or {}).get('id'): _source(b.source)
                           for b in shown if b.source_id}.values() if x]
    return {'reply': intro + ask + '\n' + '\n'.join(lines), 'sources': sources, 'actions': []}


def lore(message):
    """Справка по олимпиаде: {reply, sources, actions}. Без модели.

    Выбирает вид события (регистрация, тур, результаты), этап и сезон. Нет
    нужного факта в этом сезоне — так и говорит, а прошлогоднюю дату даёт
    только с пометкой. Про БВИ отвечает льготами из базы, не датой тура.
    """
    from olympiads.models import current_academic_year

    olympiad = _olympiad(message)
    if olympiad is None:
        return {'reply': 'Про какую олимпиаду вопрос: ВсОШ, МОШ или «Высшая проба»? '
                         'И какой этап?', 'sources': [], 'actions': []}
    detail = reverse('olympiads:detail', args=[olympiad.slug])
    actions = [{'id': 'olympiad', 'label': 'Страница олимпиады', 'href': detail}]
    if BENEFIT.search(message):
        found = _benefits(olympiad, message)
        found['actions'] = actions
        return found
    kind = next((k for k, rx in KINDS if re.search(rx, message, re.I)), 'stage')
    stage_code = next((code for code, rx in STAGES if re.search(rx, message, re.I)), None)
    events = olympiad.events.select_related('stage', 'source')
    if stage_code:
        events = events.filter(stage__code=stage_code)
    season = current_academic_year()
    if SCHEDULE.search(message):
        rows = list(events.filter(academic_year=season).order_by('date_start', 'pk')[:8])
    else:
        rows = list(events.filter(kind=kind, academic_year=season).order_by('date_start', 'pk')[:4])
    old = None
    if not rows:
        old = events.filter(kind=kind).exclude(academic_year=season).order_by(
            '-academic_year', 'date_start').first()
    if not rows and old is None:
        sources = [x for x in [_source(olympiad.source)] if x]
        return {'reply': 'Проверенной даты по %s на этот сезон на сайте нет. Смотри официальный '
                         'сайт организатора; когда дату сверим, она появится на странице '
                         'олимпиады.' % olympiad.name_short, 'sources': sources, 'actions': actions}
    if old is not None:
        reply = ('На сезон %s такой даты на сайте ещё нет. В сезоне %s было так: %s. '
                 'Это ориентир, а не дата этого года.' % (season, old.academic_year,
                                                         _line(olympiad, old)))
        rows = [old]
    elif len(rows) == 1:
        reply = '%s, %s. %s.' % (olympiad.name_short, season, _line(olympiad, rows[0]))
        if rows[0].stage_id and rows[0].stage.how_to_qualify and rows[0].kind == 'stage':
            reply += ' Как попасть: ' + rows[0].stage.how_to_qualify.split('. ')[0].rstrip('.') + '.'
    else:
        reply = '%s, %s:\n%s' % (olympiad.name_short, season,
                                 '\n'.join(_line(olympiad, e) for e in rows))
        if not stage_code and not SCHEDULE.search(message):
            reply += '\nКакой этап тебе нужен?'
    srcs = {}
    for e in rows:
        src = _source(e.source or olympiad.source)
        if src:
            srcs[src['id']] = src
    reply += '' if srcs else ' Источник на сайте не указан: сверь с официальным сайтом.'
    return {'reply': reply, 'sources': list(srcs.values()), 'actions': actions}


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

def _tokens(problem):
    parts = ' '.join('%s %s' % (p.label or '', p.statement or '') for p in problem.parts.all())
    return re.findall(r'\S+', '%s %s' % (problem.statement or '', parts))


def _distinct(mine, others, width=8):
    """Кусок МОЕГО текста, которого нет ни у одного другого варианта, или ''.

    Сравниваем словами, а не по общему префиксу: у трёх вариантов два могут
    совпадать дольше, а различие стоять в пункте б или в числе внизу условия.
    """
    other_texts = [' %s ' % ' '.join(o) for o in others]
    for i in range(len(mine)):
        for n in (1, 2, 3):
            piece = ' '.join(mine[i:i + n])
            if len(piece) >= 2 and any(ch.isdigit() or ch.isalpha() for ch in piece) and \
                    all(' %s ' % piece not in t for t in other_texts):
                lo = max(0, i - width // 2)
                return ' '.join(mine[lo:i + n + width // 2])
    return ''


def variant_choices(message):
    """«МОШ 2026 отбор 9 №9» → варианты задания, если их больше одного.

    Возвращает None, если номер не распознан, или {reply, actions}: начало
    условия и отличительная строка у каждого варианта, выбор — только явный.
    Оценивать до выбора нельзя, первый вариант по умолчанию не берётся. Если
    два варианта неразличимы по тексту, просим код варианта, а не угадываем.
    """
    from catalog.filters import base_queryset
    from olympiads.models import OlympiadVariantItem

    olympiad = _olympiad(message)
    m_num = re.search(r'№\s*(\d{1,3})', message)
    m_grade = re.search(r'\b(\d{1,2})\s*(?:кл\w*)?\s*№', message) or re.search(
        r'\b(\d{1,2})\s*кл', message)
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
    stage_code = next((code for code, rx in STAGES if re.search(rx, message, re.I)), None)
    if stage_code:
        # Этап сужает выбор, только если комплекты им размечены: пустой этап у
        # старых комплектов не должен прятать все варианты.
        staged = items.filter(variant__stage__code=stage_code)
        if staged.values('problem_id').distinct().count() >= 2:
            items = staged
    items = list(items.order_by('task_variant', 'pk')[:12])
    if len({i.problem_id for i in items}) < 2:
        return None
    toks = {i.problem_id: _tokens(i.problem) for i in items}
    lines, actions, unclear = [], [], []
    for n, item in enumerate(items, 1):
        label = item.task_variant or str(n)
        others = [toks[j.problem_id] for j in items if j.problem_id != item.problem_id]
        diff = _distinct(toks[item.problem_id], others)
        start = (item.problem.statement or '').strip()[:SNIPPET]
        if diff:
            lines.append('Вариант %s: «%s…» Отличие: «%s».' % (label, start, diff))
        else:
            unclear.append(label)
            lines.append('Вариант %s: «%s…» По тексту не отличается от другого варианта.'
                         % (label, start))
        actions.append({'id': 'v%d' % item.problem_id, 'label': 'Мой вариант %s' % label,
                        'problem_id': item.problem_id,
                        'href': reverse('catalog:problem_detail', args=[item.problem_id])})
    head = ('У этого номера несколько вариантов. Выбери свой, оценивать до выбора не буду.')
    if unclear:
        head += (' Варианты %s по тексту не различить: посмотри код или номер варианта на '
                 'листе и напиши его.' % ', '.join(unclear))
    return {'reply': head + '\n' + '\n'.join(lines), 'actions': actions, 'sources': []}
