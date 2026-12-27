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
    ('mosh', r'\bмош(?:а|е|у|ем|ом)?\b|московск\w+ олимпиад'),
    ('vp', r'\bвп\b|высш\w+ проб'),
)
#: Олимпиаду назвали по имени.
OLYMPIAD = re.compile('|'.join(rx for _, rx in ALIASES), re.I)
#: Как называют этапы → код этапа.
STAGES = (
    ('sch', r'школьн'), ('mun', r'муниц|\bмун\b'), ('reg', r'регион|\bрег\b|\bрега\b'),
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
    # «Рег» и «муниц» без названия — этапы ВсОШ: у МОШ и ВП таких этапов нет.
    if VSEROS_ONLY.search(message):
        return Olympiad.objects.filter(slug='vseros', is_published=True,
                                       is_placeholder=False).first()
    return None


NAMES = {'vseros': 'ВсОШ', 'mosh': 'МОШ', 'vp': 'Высшая проба'}


def named_olympiad(message):
    """Какую олимпиаду назвали словами (без базы): 'ВсОШ', 'МОШ', 'Высшая проба' или ''."""
    for slug, rx in ALIASES:
        if re.search(rx, message or '', re.I):
            return NAMES[slug]
    return 'ВсОШ' if VSEROS_ONLY.search(message or '') else ''


#: «Муниципальные облигации» и «муниципалитет» не этап олимпиады.
VSEROS_ONLY = re.compile(r'\bрег\b|\bрега\b|\bрегу\b|\bрегион\w* этап|\bмуниц(?:ип)?\b|\bмуниципал(?:а|е|у|ом|к\w)?\b|'
                         r'муниципальн\w+(?=\s+(?:этап|тур|олимп)|\s*(?:[?.!,]|$))|школьн\w* этап|школк', re.I)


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
#: Вопрос про дату. Остальное (допуск, апелляция, архив, перечень) датой не отвечаем.
DATE_Q = re.compile(r'когда|\bдат[аыуе]\b|числ[оа]|срок|до какого|во сколько|дедлайн|'
                    r'(?:январ|феврал|март|апрел|ма[яе]\b|ноябр|декабр|октябр)|точно\?|'
                    r'начн[её]тся|законч|откро|закро|результат|итог|объяв|опублик', re.I)
ADMISSION = re.compile(r'допуск|допуст|пройти на|попасть на|приглаш|проход', re.I)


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
                         'И какой этап?', 'sources': [], 'actions': [], 'unknown': True}
    detail = reverse('olympiads:detail', args=[olympiad.slug])
    actions = [{'id': 'olympiad', 'label': 'Страница олимпиады', 'href': detail}]
    if BENEFIT.search(message):
        found = _benefits(olympiad, message)
        found['actions'] = actions
        return found
    if not DATE_Q.search(message) and not SCHEDULE.search(message):
        return _topic_answer(olympiad, message, actions)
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
                         'олимпиады.' % olympiad.name_short, 'sources': sources, 'actions': actions,
                'no_fact': True}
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


def _find_olympiad(name):
    from olympiads.models import Olympiad

    hit = _olympiad(name)
    if hit is None and name.strip():
        rows = Olympiad.objects.filter(is_published=True, is_placeholder=False)
        want = name.lower().strip(' «»"')
        hit = next((o for o in rows if want in o.name_full.lower() or o.name_short.lower() in want
                    or want in o.name_short.lower()), None)
    return hit


def facts(name, stage='', university='', year=None):
    """Факты об олимпиаде из базы сайта для нового помощника: полями, с сезоном и источником.

    `_source` у строк — словарь источника, номер ему даёт набор инструментов. Факта нет —
    пустой список и подсказка, где сверить: дата прошлого сезона приходит с пометкой.
    """
    from olympiads.models import Olympiad, current_academic_year

    olympiad = _find_olympiad(name)
    if olympiad is None:
        names = Olympiad.objects.filter(is_published=True, is_placeholder=False).values_list('name_short', flat=True)
        return {'found': False, 'known': list(names[:40]), 'note': 'В базе этой олимпиады нет: ищи в интернете.'}
    season = current_academic_year()
    code = next((c for c, rx in STAGES if re.search(rx, stage, re.I)), None) if stage else None
    stages = olympiad.stages.all()
    events = olympiad.events.select_related('stage', 'source')
    if code:
        stages, events = stages.filter(code=code), events.filter(stage__code=code)
    now = list(events.filter(academic_year=season).order_by('date_start', 'pk')[:14])
    past = [] if now else list(events.exclude(academic_year=season).order_by('-academic_year', 'date_start')[:6])
    out = {'found': True, 'olympiad': olympiad.name_full, 'season_now': season,
           'stages': [{k: v for k, v in (
               ('name', st.name), ('format', st.get_format_display()), ('duration_minutes', st.duration_minutes),
               ('max_score', st.max_score), ('how_to_qualify', st.how_to_qualify[:400])) if v}
               for st in stages.order_by('order')[:8]],
           'events': [{'stage': e.stage.name if e.stage_id else '', 'what': e.get_kind_display(), 'when': _when(e),
                       'season': e.academic_year, 'status': STATUS_WORDS.get(e.date_status, 'статус не указан'),
                       'region': e.region, '_source': _source(e.source or olympiad.source)} for e in now + past],
           'levels': [{'season': row.academic_year, 'level': row.level, 'status': row.get_approval_status_display(),
                       '_source': _source(row.source)} for row in olympiad.levels.select_related('source')
                      .order_by('-academic_year')[:2]] if hasattr(olympiad, 'levels') else [],
           'sites': [u for u in (olympiad.official_url, olympiad.registration_url, olympiad.archive_url) if u]}
    if not any(e.date_start for e in now):
        out['note'] = ('Точных дат сезона %s в базе сайта нет, но их могли уже объявить: не пиши, что приказа или графика '
                       'ещё нет. Найди их через web_search. Поиска нет: скажи, что на сайте даты пока нет, и назови '
                       'официальный сайт.%s' % (season, ' Даты прошлых сезонов ниже это только ориентир.' if past else ''))
    if university or year:
        rows = olympiad.benefits.select_related('program', 'source').order_by('-admission_year', 'program__order')
        if year:
            rows = rows.filter(admission_year=int(year))
        words = [w.lower() for w in re.findall(r'[а-яёa-z]{3,}', university, re.I)]
        rows = [b for b in rows[:80] if not words or any(w in ('%s %s %s' % (
            b.program.university_short, b.program.university_name, b.program.program_name)).lower() for w in words)]
        out['benefits'] = [{'university': b.program.university_short, 'program': b.program.program_name,
                            'admission_year': b.admission_year, 'gives': b.gives_label,
                            'who': b.get_who_gets_display() if b.who_gets else '',
                            'ege_from': b.confirm_min_score, '_source': _source(b.source)} for b in rows[:10]]
        if not rows:
            out['benefits_note'] = 'Проверенных записей о такой льготе нет: смотри правила приёма вуза.'
    return out


def _topic_answer(olympiad, message, actions):
    """Вопрос не про дату: допуск, апелляция, архив, уровень. Даты сюда не подмешиваем.

    Из базы — только «как попасть» этапа, если спрашивают про допуск. Остальное
    добавит справочник (`evidence.lore_reply`): где это проверить.
    """
    lines = []
    if ADMISSION.search(message):
        code = next((c for c, rx in STAGES if re.search(rx, message, re.I)), None)
        stages = olympiad.stages.exclude(how_to_qualify='')
        if code:
            stages = stages.filter(code=code)
        for st in stages[:2]:
            lines.append('%s, %s: %s' % (olympiad.name_short, st.name.lower(), st.how_to_qualify))
    sources = [x for x in [_source(olympiad.source)] if x]
    reply = '\n'.join(lines) or ('Точного ответа на это в данных сайта нет. Сверь на официальном '
                                  'сайте %s.' % olympiad.name_short)
    return {'reply': reply, 'sources': sources, 'actions': actions, 'no_fact': not lines}


# ─── Поиск задач ──────────────────────────────────────────────────────────

def _card(problem):
    title = (problem.title or '').strip() or (problem.statement or '').strip()[:60]
    return {'id': 'p%d' % problem.pk, 'label': title, 'problem_id': problem.pk,
            'href': reverse('catalog:problem_detail', args=[problem.pk])}


def find(message, current=None, limit=3, user=None, topics=None, shown=None):
    """Задачи из живой выдачи каталога: точный номер или просьба словами.

    Номер открывается, только если задача видна в каталоге. Остальное —
    `finder.pick`: тема, количество, сложность, «похожую, но с…».
    """
    from catalog.assistant import finder
    from catalog.filters import base_queryset

    number = re.search(r'(?:№|номер|задач\w*|открой)\s*(\d{1,6})\b', message, re.I)
    missing = ''
    if number:
        pk = int(number.group(1))
        hit = base_queryset('catalog').filter(pk=pk).first()
        if hit is not None:
            return {'reply': 'Задача %d открыта в каталоге.' % pk, 'actions': [_card(hit)],
                    'sources': []}
        missing = 'Задачи %d в каталоге сейчас нет: её сняли или номер из старого плана. ' % pk
    found, req, notes = finder.pick(message, user=user, current=current, topics=topics,
                                    shown=shown)
    if not found and shown:
        return {'reply': ' '.join(notes) if notes else
                'Других задач по этой теме в открытом каталоге нет, кроме уже показанных.',
                'sources': [], 'actions': [finder.catalog_action(message, topics),
                                           {'id': 'map', 'label': 'Карта тем',
                                            'href': reverse('catalog:topic_map')}]}
    if not found:
        ask = 'Назови тему или идею, и я подберу.' if missing else \
            'В каталоге по этим словам ничего не нашёл. Опиши идею иначе или выбери тему на карте.'
        if notes and (req['must'] or req['avoid']):
            # Точные условия не выполнены: честно и с предложением ослабить одно (ревью 20.12).
            ask = ' '.join(notes)
        return {'reply': missing + ask, 'sources': [],
                'actions': [finder.catalog_action(message),
                            {'id': 'map', 'label': 'Карта тем', 'href': reverse('catalog:topic_map')}]}
    head = 'Подобрал %d' % len(found) if len(found) > 1 else 'Подобрал одну'
    what = finder.describe(req)
    reply = missing + head + (' (%s)' % what if what else '') + ':'
    if notes:
        reply += ' ' + ' '.join(notes)
    return {'reply': reply, 'actions': [finder.action(p) for p in found], 'sources': []}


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
