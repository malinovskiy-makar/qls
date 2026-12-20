"""Новый стиль раздела «Олимпиады» (19.12.2026, флаг OLYMPIADS_V2).

Здесь ТОЛЬКО подготовка к показу: какой шаблон взять, какой знак олимпиады
нарисовать, как разложить уже посчитанные навигатором строки по экрану
нового макета. Чисел этот модуль не считает и в базу не пишет: числа —
`navigator.py` и `services.py`, как и раньше.

⚠️ Разделитель «·» в тексте интерфейса нового стиля не используется (решение
владельца): строки навигатора вида «DANO · заключительный тур» здесь режутся
на название и подпись.
"""
from django.conf import settings
from django.templatetags.static import static

from .models import Olympiad


def enabled():
    return bool(getattr(settings, 'OLYMPIADS_V2', False))


def tpl(name):
    """Шаблон экрана: новый из v2/, если флаг включён, иначе прежний."""
    return 'olympiads/{}{}'.format('v2/' if enabled() else '', name)


# Знаки олимпиад по слагу. Файлы — static/olympiads/logos/. `plate` — цвет
# подложки (токен --o2-plate-<код> в _tokens.html; пусто — белая), `fit`:
# contain — знак целиком с полями, cover — на всю подложку, `pad` — поля
# (класс o2-pad-<размер>). Нет знака — подложка с названием словами.
LOGOS = {
    'vseros': {'file': 'vseros-econ.svg', 'pad': 'l'},
    'vp': {'file': 'vp.webp', 'pad': 's'},
    'mosh': {'file': 'mosh.svg', 'pad': 'xl'},
    'pleh': {'file': 'rea.svg', 'pad': 'xl'},
    'och': {'file': 'och.svg', 'pad': 'm'},
    'sb': {'file': 'sb.webp', 'plate': 'sb', 'pad': 's'},
    'spbgu': {'file': 'spbgu.webp', 'pad': 'm'},
    'ranepa': {'file': 'ranepa.webp', 'pad': 'm'},
    'mis': {'file': 'uni-fa.webp', 'pad': 'm'},
    'ieo': {'file': 'ieo.webp', 'pad': 'm'},
    'dano': {'file': 'dano.webp', 'plate': 'dano', 'pad': 'xs'},
    'nes': {'file': 'nes.webp', 'pad': 'l'},
    'kolokolnikov': {'file': 'kolokolnikov.webp', 'plate': 'kolokolnikov', 'pad': 'xs'},
    'volnc': {'file': 'volnc.webp', 'pad': 's'},
    'vernadsky': {'file': 'vernadsky.webp', 'plate': 'vernadsky', 'pad': 'portrait'},
    'lom': {'file': 'lom.webp', 'pad': 's'},
    'kondrat': {'plate': 'kondrat', 'mono': 'Олимпиада имени Н.\u00a0Д.\u00a0Кондратьева'},
}

# Знаки вузов для таблицы льгот: по короткому названию вуза в базе.
UNI_LOGOS = {
    'ВШЭ-РЭШ': ('uni-hse.webp', 'nes.webp'),
    'МГУ': ('uni-msu.webp',),
    'ФЭН ВШЭ': ('uni-hse.webp',),
    'МИЭФ ВШЭ': ('uni-icef.webp',),
    'СПбГУ': ('uni-spbu.webp',),
    'Финуниверситет': ('uni-fa.webp',),
    'РАНХиГС': ('ranepa.webp',),
    'РЭУ': ('rea.svg',),
}


def logo(olympiad):
    """Знак олимпиады для карточки: картинка, подложка, поля."""
    spec = LOGOS.get(SUBJECT_PROFILES.get(olympiad.slug, (olympiad.slug,))[0], {})
    # Знак из набора нового стиля сильнее загруженного в админке: старые
    # загрузки (МОШ, Сибириада) — превью сайта, а не знак олимпиады.
    src = ''
    if spec.get('file'):
        src = static('olympiads/logos/' + spec['file'])
    elif olympiad.logo:
        src = olympiad.logo.url
    return {
        'src': src,
        'plate': spec.get('plate', ''),
        'pad': spec.get('pad', 'm'),
        'mono': spec.get('mono', '') or ('' if src else olympiad.name_full),
        'alt': 'Знак: {}'.format(display_name(olympiad)),
        'portrait': spec.get('pad') == 'portrait',
    }


def uni_logos(university_short):
    return [{'src': static('olympiads/logos/' + f), 'alt': university_short}
            for f in UNI_LOGOS.get(university_short, ())]


def split_title(title):
    """«DANO · заключительный тур» → («DANO», «Заключительный тур»)."""
    head, sep, tail = (title or '').partition(' · ')
    if not sep:
        return title, ''
    return head, tail[:1].upper() + tail[1:]


def no_dots(text):
    """Строка навигатора без разделителя «·»: части через запятую."""
    return ', '.join(p.strip() for p in (text or '').split('·') if p.strip())


LEVEL_SECTIONS = (
    ('1', 'I уровень'),
    ('2', 'II уровень'),
    ('3', 'III уровень'),
    ('other', 'Вне перечня'),
)


def level_word(row):
    olympiad = row['olympiad']
    if olympiad.kind == Olympiad.Kind.VSOSH:
        return 'Государственная'
    if olympiad.kind == Olympiad.Kind.INTERNATIONAL:
        return 'Международная'
    if row.get('level'):
        return '{} уровень'.format({1: 'I', 2: 'II', 3: 'III'}.get(row['level'], row['level']))
    return 'Вне перечня'


def grades_word(olympiad):
    if olympiad.grade_min and olympiad.grade_max:
        if olympiad.grade_min == olympiad.grade_max:
            return '{} класс'.format(olympiad.grade_min)
        return '{}–{} класс'.format(olympiad.grade_min, olympiad.grade_max)
    return ''


# Профили одной олимпиады по другому предмету (макет Main): карточка
# с названием и знаком основной олимпиады и строкой предмета под ним.
SUBJECT_PROFILES = {
    'vp-fingram': ('vp', 'Финансовая грамотность'),
    'vp-ob': ('vp', 'Основы бизнеса'),
    'mosh-fingram': ('mosh', 'Финансовая грамотность'),
    'mosh-entrepreneurship': ('mosh', 'Предпринимательство'),
}

# Порядок карточек как на холсте: основная олимпиада, рядом её профили,
# дальше остальные. Чего в списке нет — в конце уровня, по рангу навигатора.
HOME_ORDER = ('vp', 'vp-fingram', 'vernadsky', 'vp-ob', 'spbgu', 'mis',
              'mosh', 'mosh-fingram', 'mosh-entrepreneurship', 'pleh', 'ranepa',
              'lom', 'ieo', 'dano', 'nes', 'sb', 'och', 'kondrat', 'kolokolnikov',
              'volnc')


def profile_of(olympiad):
    """(слаг основной олимпиады, предмет) для профиля; иначе (None, '')."""
    return SUBJECT_PROFILES.get(olympiad.slug, (None, ''))


def display_name(olympiad):
    """Название на карточке: у профиля — имя основной олимпиады."""
    base, _subject = profile_of(olympiad)
    if base:
        return {'vp': 'Высшая проба', 'mosh': 'МОШ'}[base]
    return olympiad.name_short


def chip_order(olympiads):
    """Чипы «Мои олимпиады» в календаре: ВсОШ, затем порядок главной; профили не отдельно."""
    rank = {slug: i for i, slug in enumerate(HOME_ORDER)}
    items = [o for o in olympiads if not profile_of(o)[0]]
    return sorted(items, key=lambda o: (o.kind != 'vsosh', rank.get(o.slug, len(rank)), o.name_short))


def home_card(row):
    olympiad = row['olympiad']
    base, subject = profile_of(olympiad)
    return {
        'row': row,
        'olympiad': olympiad,
        'name': display_name(olympiad),
        'subject': subject,
        'logo': logo(olympiad),
        'level': level_word(row),
        'grades': grades_word(olympiad),
        'solve': row['has_tasks'],
    }


def _section_title(code, title, cards):
    """«II уровень · перечень 2026/27»: сезон, если он у всех карточек раздела один."""
    if code == 'other':
        return title
    years = {c['row'].get('level_year') for c in cards}
    if len(years) == 1 and None not in years and '' not in years:
        return '{} · перечень {}'.format(title, years.pop())
    return title


def home_sections(rows):
    """Главная по макету: ВсОШ отдельно сверху, дальше по уровням перечня.

    Профили по финансовой грамотности и основам бизнеса стоят в своём
    уровне рядом с основной олимпиадой, как на холсте, а не отдельным блоком.
    """
    hero = None
    buckets = {code: [] for code, _ in LEVEL_SECTIONS}
    for row in rows:
        olympiad = row['olympiad']
        card = home_card(row)
        if olympiad.kind == Olympiad.Kind.VSOSH and hero is None:
            hero = card
            continue
        level = row.get('level')
        code = str(level) if level in (1, 2, 3) else 'other'
        buckets[code].append(card)
    order = {slug: i for i, slug in enumerate(HOME_ORDER)}
    for code in buckets:
        buckets[code].sort(key=lambda c: order.get(c['olympiad'].slug, len(order)))
    sections = [{'title': _section_title(code, title, buckets[code]), 'cards': buckets[code]}
                for code, title in LEVEL_SECTIONS if buckets[code]]
    return hero, sections


def feed_tiles(cal_rows):
    """«Ближайшее» на главной: первые строки календаря, те же подписи."""
    return [{'date': r['date'], 'name': r['name'], 'stage': r['what'],
             'soft': r['soft'], 'status': r['hint'], 'slug': r['olympiad'].slug}
            for r in [r for r in cal_rows if not r['soft']][:5]]


def resume_line(cont):
    """Подпись баннера «Вы не закончили вариант», как на холсте:
    «ВсОШ, региональный этап 2025/26, 9 класс. Решено 5 из 8, таймер идёт:
    осталось 1:12». Без разделителя «·».
    """
    if not cont:
        return ''
    stage = cont['stage_season']
    first, _sp, rest = stage.partition(' ')
    if 'этап' not in stage and 'тур' not in stage:
        stage = '{} этап {}'.format(first, rest).strip()
    head = '{}, {}, {}'.format(cont['olympiad'].name_short, stage, cont['grades'])
    attempt = cont['tour']['state'].get('attempt') if cont.get('resume') else None
    if attempt is None:
        sub = no_dots(cont.get('sub', ''))
        return '{}. {}'.format(head, sub[:1].upper() + sub[1:]) if sub else head
    from problems.exam_engine import seconds_remaining
    total = attempt.variant.items.filter(excluded=False).values('problem_id').distinct().count()
    done = (attempt.drafts.exclude(answer_draft='', solution_draft='')
            .values('problem_id').distinct().count())
    line = '{}. Решено {} из {}'.format(head, done, total)
    left = seconds_remaining(attempt) if attempt.expires_at else None
    if left is not None:
        h, m = divmod(max(int(left), 0) // 60, 60)
        line += ', таймер идёт: осталось {}:{:02d}'.format(h, m)
    return line


def take_title(olympiad, info):
    """Строка полосы тура: «ВсОШ, региональный этап 2025/26, 9 класс, 1 тур»."""
    stage = (info['stage_short'] or '').lower()
    if stage and 'этап' not in stage and 'тур' not in stage:
        stage += ' этап'
    parts = [olympiad.name_short, '{} {}'.format(stage, info['season']).strip(), info['grades']]
    if any(ch.isdigit() for ch in info['label']):
        parts.append(info['label'].lower())
    return ', '.join(p for p in parts if p)


# Части тура (макет Take): «Часть 1, один ответ» в сетке номеров и
# «Часть 1  один ответ, 2 балла» над заданиями. Вид части — по виду заданий.
PART_SHORT = {'radio': 'один ответ', 'checkbox': 'несколько ответов',
              'short': 'краткий ответ', 'full': 'задачи'}
PART_RULE = {'radio': 'один ответ', 'checkbox': 'все верные ответы',
             'short': 'только ответ', 'full': 'полное решение'}


def take_kind(row):
    """Вид задания на экране тура: radio, checkbox, short (только поле ответа) или full."""
    if row['is_test']:
        return row['kind']
    return 'short' if row['answer_fields'] else 'full'


def take_groups(rows):
    """Задания тура по частям: номер «1.3» — часть 1.

    Части — только если номер с точкой у КАЖДОГО задания и частей больше
    одной; иначе одна группа «Задания» без заголовка (МОШ: 1…30).
    """
    from .templatetags.olymp_tags import points_label
    groups = []
    for row in rows:
        num = str(row['number'])
        key = num.split('.', 1)[0] if '.' in num else ''
        if not groups or groups[-1]['key'] != key:
            groups.append({'key': key, 'rows': []})
        groups[-1]['rows'].append(row)
    if len(groups) < 2 or any(not g['key'] for g in groups):
        return [{'key': '', 'title': '', 'short': 'Задания', 'rule': '', 'rows': list(rows)}]
    for g in groups:
        kinds = {take_kind(r) for r in g['rows']}
        kind = kinds.pop() if len(kinds) == 1 else ''
        points = {r['points'] for r in g['rows']}
        g['title'] = 'Часть ' + g['key']
        g['short'] = g['title'] + (', ' + PART_SHORT[kind] if kind else '')
        rule = [PART_RULE[kind]] if kind else []
        if len(points) == 1 and None not in points:
            rule.append(points_label(points.pop()))
        g['rule'] = ', '.join(rule)
    return groups


# ── Страница олимпиады (макет Olympiad) ─────────────────────────────────

def _cell_chip(cell):
    if cell['grades_label']:
        return cell['grades_label']
    if len(cell['grades']) == 1:
        return '{} класс'.format(cell['grades'][0])
    return 'Все классы'


# Под вариантами одного тура (19.12.2026): почему их несколько и что решать.
VARIANTS_NOTE = ('На олимпиаде каждый участник решал один вариант. '
                 'Выберите любой: задания в вариантах разные.')


def variant_picker(olympiad, page, stage='', season='', grade=None):
    """Блок «Прошлые варианты»: вкладка этапа, учебный год, класс.

    Всё переключается адресом (`?stage=&season=&grade=#variants`), без JS.
    Возвращает None, если заданий у олимпиады нет.
    """
    from urllib.parse import urlencode
    grids = page['grids']
    if not grids:
        return None
    grid = next((g for g in grids if g['code'] == stage), grids[0])
    rows = [r for r in grid['rows'] if not r['empty']]
    if not rows:
        return None
    row = next((r for r in rows if r['label'] == season), rows[0])
    cells = [c for c in row['cells'] if not c.get('empty')]
    cell = next((c for c in cells if grade in c['grades']), cells[0])

    def href(**change):
        params = {'stage': grid['code'], 'season': row['label'],
                  'grade': cell['grades'][0]}
        params.update(change)
        return '?' + urlencode(params) + '#variants'

    # «В конце сравним с проходным» обещаем, только если экран результата
    # это сравнение покажет: правило то же, что в `result_extras` (аудит 19.12).
    compares = False
    if grid['code'] == 'reg' and len(cell['grades']) == 1:
        from . import services
        pass_rows, _years = services.pass_score_rows(olympiad, years_back=6)
        compares = any(r['grade'] == cell['grades'][0]
                       and any(not c['missing'] for c in r['cells'])
                       for r in pass_rows)
    tours = []
    for tour in cell['tours']:
        state = tour['state']
        tours.append(dict(tour, done=state['status'] == 'done',
                          started=state['status'] == 'started',
                          hours=_hours(tour['minutes']), compares=compares))
    title = '{} {}, {}'.format(grid['name'].split(' (')[0], row['label'],
                               _cell_chip(cell).lower() if cell['grades_label'] else _cell_chip(cell))
    trainer = olympiad.slug == 'vp' and grid['code'] in ('qual', 'q', 'q2')
    return {
        'grid': grid, 'row': row, 'cell': cell, 'tours': tours,
        'title': title,
        'variants_note': VARIANTS_NOTE if cell.get('has_variants') else '',
        'meta': '{}{}'.format(('{}, в каждом {}'.format(cell['variants_label'], cell['tasks_label'])
                               if cell.get('variants_label') else cell['tasks_label']),
                              ', критерии жюри у всех заданий' if cell['all_criteria']
                              else ', разборы у всех заданий' if cell['all_solution'] else ''),
        'tabs': [{'n': i + 1, 'label': g['short'], 'on': g is grid,
                  'href': '?' + urlencode({'stage': g['code']}) + '#variants'}
                 for i, g in enumerate(grids)],
        'seasons': [{'label': r['label'], 'on': r is row,
                     'href': '?' + urlencode({'stage': grid['code'], 'season': r['label'],
                                              'grade': cell['grades'][0]}) + '#variants'}
                    for r in rows],
        'chips': [{'label': _cell_chip(c), 'on': c is cell,
                   'href': href(grade=c['grades'][0])} for c in cells],
        'trainer': trainer,
    }


def _hours(minutes):
    if not minutes:
        return ''
    h, m = divmod(int(minutes), 60)
    if not h:
        return '{} мин'.format(m)
    if not m:
        return '{} ч'.format(h)
    if m == 30:
        return '{},5 ч'.format(h)
    return '{} ч {} мин'.format(h, m)


BENEFIT_PILLS = {
    'bvi': ('Без экзаменов', 'ok'),
    'score_100': ('100 баллов ЕГЭ', 'acc'),
    'none': ('Нет', ''),
}


def benefit_rows(benefits):
    """Таблица льгот: программа, победителю, призёру, ЕГЭ для подтверждения.

    Берётся последний год поступления. Строки «льготы нет» уходят вниз.
    """
    if not benefits:
        return [], None
    year = max(b.admission_year for b in benefits)
    rows = []
    for b in benefits:
        if b.admission_year != year:
            continue
        winner = BENEFIT_PILLS.get(b.benefit_type, BENEFIT_PILLS['none'])
        prize = BENEFIT_PILLS['none'] if b.who_gets == b.WhoGets.WINNERS else winner
        confirm = b.confirm_label
        rows.append({
            'prog': b.program.program_name,
            'uni': b.program.university_name or b.program.university_short,
            'logos': uni_logos(b.program.university_short),
            'winner': winner, 'prize': prize,
            'ege': 'Не нужно' if confirm in ('Не требуется', '—') else confirm[:1].upper() + confirm[1:],
            'ege_soft': confirm in ('Не требуется', '—'),
            'none': b.benefit_type == 'none',
        })
    rows.sort(key=lambda r: r['none'])
    return rows, year


def stage_flow(summary, nearest):
    """Этапы карточками со стрелками; текущий — ближайший по календарю."""
    from .navigator import approx_pill
    flow = []
    for s in summary:
        event = s['event']
        pill = ''
        if event is not None and event.is_confirmed:
            when = event.display_date
        elif s['when']:
            when = s['when']
            pill = approx_pill(event) if not s['passed'] else ''
        elif event is not None:
            # Статус сам и есть подпись: без второй пометки, иначе выходило
            # «Ждём объявления ожидается» (аудит 19.12).
            when = event.status_word
        else:
            when = ''
        flow.append({
            'n': s['number'], 'name': s['title'].replace(' этап', '').split(' (')[0],
            'when': when[:1].upper() + when[1:],
            'soft': bool(pill), 'pill': pill,
            # Пояснение к подтверждённой дате: дни по классам, кому этап,
            # туры внутри окна (аудит 19.12: «31 января – 7 февраля» не
            # говорит, в какой день пишет 8 класс).
            'note': (event.approx_text or '').strip() if event is not None and event.is_confirmed else '',
            'passed': s['passed'],
            'now': nearest is not None and event is not None and event.pk == nearest.pk,
            'pts': flow_points(s),
            'regional': False,
            'law': False,
        })
    if flow and not any(f['now'] for f in flow):
        nxt = next((f for f in flow if not f['passed']), None)
        if nxt:
            nxt['now'] = True
    for i, f in enumerate(flow):
        f['before'] = any(x['now'] for x in flow[i + 1:])
    return flow


def flow_points(s):
    """Не больше двух коротких пунктов у этапа, как на холсте:
    «2 тура по 3,5 ч» и «Только задачи», «3 ч, 100 баллов»."""
    import re
    stage = s['stage']
    tours = re.match(r'(\d+) тур', s['meta'] or '')
    hours = _hours(stage.duration_minutes)
    first = ''
    if tours and hours:
        first = '{} тура по {}'.format(tours.group(1), hours)
    elif hours:
        first = hours
    if stage.max_score and not tours:
        first = (first + ', ' if first else '') + '{} {}'.format(
            stage.max_score, 'баллов' if stage.max_score % 10 in (0, 5, 6, 7, 8, 9)
            or 11 <= stage.max_score % 100 <= 14 else 'балла' if stage.max_score % 10 in (2, 3, 4) else 'балл')
    pts = [first] if first else []
    if stage.has_test_part is True:
        pts.append('Тест и задачи')
    elif stage.has_test_part is False:
        pts.append('Только задачи')
    if s['regional_format'] and len(pts) < 2:
        pts.append('Формат свой в каждом регионе')
    if s['law_note'] and len(pts) < 2:
        pts.append('Льготу даёт диплом этого этапа')
    return pts[:2]


def pass_panels(score_rows):
    """Проходной на заключительный: панель столбцов на каждый класс."""
    panels = []
    for i, r in enumerate(score_rows):
        cells = [c for c in r['cells'] if not c['missing']]
        bars = []
        for j, c in enumerate(cells):
            bars.append({'year': c['year'], 'v': c['value'], 'max': c['max_value'],
                         'pct': c['pct'], 'h': max(8, round(c['pct'] * 2)),
                         'last': j == len(cells) - 1})
        if bars:
            panels.append({'grade': r['grade'], 'bars': bars, 'first': not panels,
                           'aria': 'Проходной балл на заключительный этап, {} класс: {}'.format(
                               r['grade'], ', '.join('{} год {} из {}'.format(b['year'], b['v'], b['max'])
                                                     for b in bars))})
    return panels


def pass_note(panels):
    """Сноска под столбцами (макет Olympiad): что значит высота и когда менялась шкала.

    Смена максимума — по самим данным: год последнего старого максимума и
    первого нового. Шкала не менялась — только первая фраза.
    """
    if not panels:
        return ''
    by_year = {}
    for p in panels:
        for b in p['bars']:
            by_year.setdefault(b['year'], b['max'])
    years = sorted(by_year)
    note = 'Высота столбца показывает долю от максимума.'
    changes = [(a, b) for a, b in zip(years, years[1:]) if by_year[a] != by_year[b]]
    if len(changes) == 1:
        a, b = changes[0]
        note += ' По {} год этап оценивали из {} баллов, с {} года из {}.'.format(
            a, _num(by_year[a]), b, _num(by_year[b]))
    return note


def diploma_panels(olympiad):
    """Пороги дипломов заключительного этапа — ТОЛЬКО из базы.

    Нет записей «на победителя» и «на призёра» — блока нет вовсе (решение
    владельца 19.12: никаких надписей «данные соберём позже»).
    """
    from .models import OlympiadScore
    scores = list(olympiad.scores.filter(
        score_type__in=(OlympiadScore.ScoreType.WINNER, OlympiadScore.ScoreType.PRIZE))
        .order_by('grade', '-year'))
    if not scores:
        return []
    out = {}
    for s in scores:
        grade = out.setdefault(s.grade, {})
        year = grade.setdefault(s.year, {'year': s.year})
        top = s.max_value or 100
        key = 'win' if s.score_type == OlympiadScore.ScoreType.WINNER else 'prize'
        year[key] = s.value
        year[key + '_x'] = round(100 * s.value / top)
        year['max'] = top
    panels = []
    for g in sorted(out, key=lambda x: (x is None, x)):
        years = [y for _, y in sorted(out[g].items(), reverse=True)]
        panels.append({'grade': g, 'years': years, 'first': not panels})
    return panels


def level_fact(olympiad, level):
    if olympiad.kind == Olympiad.Kind.VSOSH:
        return 'Государственная, выше перечня'
    # Аудит 19.12: уровень меняется от сезона к сезону (МОШ II → III,
    # Плехановская III → II), поэтому сезон перечня подписан всегда.
    year = getattr(level, 'academic_year', '') or ''
    if level and getattr(level, 'level', None):
        return '{} уровень перечня {}'.format(
            {1: 'I', 2: 'II', 3: 'III'}.get(level.level, level.level), year).strip()
    if olympiad.kind == Olympiad.Kind.INTERNATIONAL:
        return 'Международная'
    return 'Вне перечня {}'.format(year).strip()


def result_extras(olympiad, variant, scored, max_score, both=None):
    """Экран результата в новом стиле: шкала с отметкой проходного и столбцы прошлых лет.

    Проходной на заключительный есть только у этапа перед заключительным
    (у ВсОШ — региональный, код 'reg') и только для одного класса комплекта.
    Проходной задан на ВЕСЬ этап, поэтому сравниваем сумму всех туров
    клетки: сдан один тур из двух — отметки нет, честнее промолчать.
    """
    from . import navigator, services
    out = {'pct': None, 'pass': None, 'bars': [], 'me_y': None}
    total, top = scored, max_score
    if both:
        total, top = both['score'], both['max']
    if total is None or not top:
        return out
    out['pct'] = max(0, min(100, round(100 * float(total) / float(top))))
    out['top'] = top
    stage = getattr(variant.stage, 'code', '') if variant.stage_id else ''
    grades = [g.grade for g in variant.grades.all()]
    if stage != 'reg' or len(grades) != 1:
        return out
    tours = 1 + len(navigator.sibling_tours(variant))
    if tours > (both['count'] if both else 1):
        out['partial'] = True
        return out
    rows, _years = services.pass_score_rows(olympiad, years_back=6)
    row = next((r for r in rows if r['grade'] == grades[0]), None)
    if row is None:
        return out
    cells = [c for c in row['cells'] if not c['missing']]
    if not cells:
        return out
    last = cells[-1]
    out['pass'] = {'year': last['year'], 'pct': last['pct'], 'value': last['value'],
                   'max': last['max_value'], 'grade': grades[0],
                   'here': round(float(last['pct']) * float(top) / 100)}
    out['gap'] = out['pct'] - last['pct']
    out['bars'] = [{'year': c['year'], 'pct': c['pct'], 'h': max(6, round(c['pct'] * 1.6)),
                    'v': c['value'], 'max': c['max_value']} for c in cells]
    out['me_h'] = round(out['pct'] * 1.6)
    return out


#: Состояние задания на экране результата (макет Result): цвет плитки и балла.
RESULT_LEGEND = (('ok', 'Верно'), ('part', 'Частично'), ('bad', 'Неверно'),
                 ('none', 'Без ответа'), ('wait', 'Проверяется'))


def _answer_letters(raw, options):
    """Значения вариантов теста → буквы «А, В», как в туре; чужое значение — как есть."""
    from .templatetags.olymp_tags import opt_letter
    order = {o['value']: i + 1 for i, o in enumerate(options)}
    vals = [v.strip() for v in str(raw or '').split(',') if v.strip()]
    return ', '.join(opt_letter(order[v]) if v in order else v for v in vals)


def result_rows(rows, sheet_counts):
    """Строки заданий для экрана результата (макет Result): состояние, «Ваш ответ» и «Верный».

    Только раскладка уже посчитанного движком: баллы, статус, ответы. У теста
    ответ буквами вариантов, у развёрнутого — «текст и 2 листа», верный — «в разборе».
    """
    from problems.assignment_rows import item_answer_form
    for row in rows:
        code = (row.get('status') or {}).get('code')
        score, top = row.get('score'), row.get('max_score')
        if code in ('waiting', 'pending', 'failed'):
            cls = 'wait'
        elif code == 'no_work' or (not row.get('answered') and not sheet_counts.get(row['problem'].pk)
                                   and not (row.get('solution_given') or '').strip()):
            cls = 'none'
        elif score is not None and top and score >= top:
            cls = 'ok'
        elif score:
            cls = 'part'
        else:
            cls = 'bad'
        row['res_cls'] = cls
        if problem_types_is_test(row['problem']):
            _kind, options = item_answer_form(row['item'])
            given = ', '.join(p['given'] for p in row['parts'] if p['given'].strip())
            correct = ', '.join(str(p['correct'] or '') for p in row['parts'] if p['correct'])
            row['given_label'] = _answer_letters(given, options) or 'нет'
            row['correct_label'] = _answer_letters(correct, options) or '—'
        else:
            sheets = sheet_counts.get(row['problem'].pk, 0)
            bits = []
            if (row.get('solution_given') or '').strip():
                bits.append('текст')
            if sheets:
                bits.append('{} {}'.format(sheets, _plural(sheets, 'лист', 'листа', 'листов')))
            row['given_label'] = ' и '.join(bits) or 'нет'
            row['correct_label'] = 'в разборе'
    return rows


def problem_types_is_test(problem):
    from problems import problem_types
    return problem_types.is_test(problem.problem_type)


def _plural(n, one, few, many):
    n = abs(int(n)) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


def result_parts(rows):
    """Карточки «Часть 1: 6 из 10» над шкалой — по тем же частям, что в туре."""
    groups = []
    for row in rows:
        num = str(row.get('number_label') or row['number'])
        key = num.split('.', 1)[0] if '.' in num else ''
        if not key:
            return []          # номера без частей (МОШ: 1…30) — карточек нет
        if not groups or groups[-1]['key'] != key:
            groups.append({'key': key, 'score': 0.0, 'max': 0.0})
        groups[-1]['score'] += float(row.get('score') or 0)
        groups[-1]['max'] += float(row.get('max_score') or 0)
    if len(groups) < 2:
        return []
    return [{'title': 'Часть ' + g['key'], 'score': g['score'], 'max': g['max'],
             'pct': round(100 * g['score'] / g['max']) if g['max'] else 0} for g in groups]


def result_topics(rows, limit=3):
    """«Подтянуть темы»: темы, где потеряно больше всего баллов (только проверенные задания)."""
    lost = {}
    for row in rows:
        if row.get('res_cls') in ('ok', 'wait') or row.get('max_score') is None:
            continue
        miss = float(row['max_score']) - float(row.get('score') or 0)
        if miss <= 0:
            continue
        for topic in row['problem'].topics.all():
            entry = lost.setdefault(topic.pk, {'topic': topic, 'lost': 0.0, 'numbers': []})
            entry['lost'] += miss
            entry['numbers'].append(str(row.get('number_label') or row['number']))
    top = sorted(lost.values(), key=lambda e: (-e['lost'], e['topic'].name))[:limit]
    for e in top:
        e['lost_word'] = _plural(round(e['lost']), 'балл', 'балла', 'баллов')
        e['numbers_label'] = ('Задание ' if len(e['numbers']) == 1 else 'Задания ') + ', '.join(e['numbers'])
    return top


def result_title(info, variant):
    """«Региональный этап 2025/26, 10 класс» (+ «, 2 тур», если туров несколько)."""
    from . import navigator
    title = '{} {}, {}'.format(navigator.stage_title(variant.stage), info['season'], info['grades'])
    if variant.tour:
        title += ', ' + info['label'].lower()
    return title


def score_note(res2, scored, max_score, waiting_nums, any_ai):
    """Фраза рядом с большим баллом: сколько не хватило до проходного, что ещё проверяется."""
    bits = []
    passed = (res2 or {}).get('pass')
    if passed and max_score and res2.get('pct') is not None and not res2.get('partial'):
        need = float(passed['pct']) * float(max_score) / 100 - float(scored or 0)
        if need > 0:
            need = round(need)
            bits.append('До проходного на заключительный не хватило {} {}.'.format(
                need, _plural(need, 'балла', 'баллов', 'баллов')))
        else:
            bits.append('Это не ниже проходного на заключительный в {} году.'.format(passed['year']))
    if waiting_nums:
        if len(waiting_nums) == 1:
            bits.append('Задача {} ещё проверяется.'.format(waiting_nums[0]))
        else:
            bits.append('Задачи {} ещё проверяются.'.format(', '.join(waiting_nums)))
    elif any_ai:
        bits.append('Развёрнутые решения проверил ИИ по критериям жюри.')
    return ' '.join(bits)


def pass_verdict(res2):
    """Фраза под заголовком графика: в каком году такой балл прошёл бы."""
    if not res2 or not res2.get('bars') or res2.get('pct') is None:
        return ''
    years = [b['year'] for b in res2['bars'] if res2['pct'] >= b['pct']]
    last = res2['bars'][-1]
    tail = 'В {} проходной был {} из {}.'.format(last['year'], _num(last['v']), _num(last['max']))
    if not years:
        return 'С таким результатом не прошли бы ни в одном из этих лет. ' + tail
    if len(years) == 1:
        head = 'С таким результатом вы прошли бы на заключительный в {} году.'.format(years[0])
    else:
        head = 'С таким результатом вы прошли бы на заключительный в {} годах.'.format(
            ', '.join(str(y) for y in years[:-1]) + ' и ' + str(years[-1]))
    return head + ' ' + tail


def _num(v):
    f = float(v)
    return str(int(f)) if f == int(f) else str(round(f, 1)).replace('.', ',')


MONTH_SHORT = ('янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен',
               'окт', 'ноя', 'дек')


def _day(d):
    return '{}\u00a0{}'.format(d.day, MONTH_SHORT[d.month - 1])


def _span(start, end):
    """«26 янв», «17–24 мар», «22 дек – 18 янв» — как на холсте."""
    if end is None or end <= start:
        return _day(start)
    if (start.year, start.month) == (end.year, end.month):
        return '{}–{}\u00a0{}'.format(start.day, end.day, MONTH_SHORT[end.month - 1])
    return '{} – {}'.format(_day(start), _day(end))


def stage_title(stage):
    """«Отборочный тур» → «Отборочный этап», без пояснений в скобках."""
    if stage is None:
        return ''
    name = stage.name.split(' (')[0].strip()
    if name in ('Отборочный тур', 'Заключительный тур'):
        name = name.replace(' тур', ' этап')
    return name


def calendar_months(season, today=None):
    """Календарь нового раздела (макет Calendar): месяцы, строка на событие.

    Даты — те же дорожки `navigator.calendar_season`, но подписи как на
    холсте: «20–25 дек», «22 дек – 18 янв», «до 20 янв». Идущий период
    («регистрация открыта до 20 января») стоит в месяце своего конца: важен
    срок, а не то, что началось в октябре. Объявление результатов в
    календарь не идёт, как на холсте; прошедшее не показываем, а считаем.
    """
    import datetime
    from .navigator import CAL_MONTH_FULL, months_in_text
    today = today or datetime.date.today()
    rows, past, undated, past_rows = [], 0, [], []
    for lane in season['lanes']:
        olympiad = lane['olympiad']
        _base, subject = profile_of(olympiad)
        for bar in lane['bars']:
            event = bar['events'][0]
            if event.kind == 'results':
                continue
            reg = len(bar['events']) == 2 or event.kind in ('registration_open', 'registration_close')
            soft = bar['kind'] != 'ok'
            gone = False
            hint = 'ожидается'
            if soft:
                span = months_in_text(event.approx_text, season['year'])
                exact = _text_day(event.approx_text)
                if exact is not None:
                    # Ориентир сам называет число («проект на 05.02.2027»):
                    # показываем его серым с пометкой «предварительно».
                    day, until = exact
                    if day < today:
                        past += 1
                        continue
                    key, hint = day, 'предварительно'
                    date = ('до\u00a0' if until else '') + _day(day)
                elif span is None or span[1] < today:  # «обычно в сентябре» в декабре — уже прошло
                    past += 1
                    continue
                else:
                    key, date = max(span[0], today.replace(day=1)), no_dots(bar['sub'])
            else:
                start = event.date_start
                end = (bar['events'][1].date_start if len(bar['events']) == 2
                       else event.date_end or start)
                gone = end < today
                if gone:
                    key, date = start, _span(start, end)
                elif event.kind == 'registration_close' or start < today:
                    key, date = end, 'до\u00a0' + _day(end)
                else:
                    key, date = start, _span(start, end)
            stage = stage_title(event.stage if getattr(event, 'stage_id', None) else None)
            if reg:
                what = 'Регистрация' + (' на ' + stage[:1].lower() + stage[1:] if stage else '')
            else:
                what = stage or 'Олимпиада'
            if subject:
                what += ', ' + subject.lower()
            if not soft and gone:
                # Прошедшее подтверждённое — в свёрнутый список «Прошедшие этапы» (макет Calendar).
                past += 1
                past_rows.append({'start': key, 'date': date, 'name': display_name(olympiad),
                                  'logo': logo(olympiad), 'olympiad': olympiad, 'what': what})
                continue
            rows.append({'start': key, 'date': date, 'soft': soft, 'hint': hint, 'olympiad': olympiad,
                         'name': display_name(olympiad), 'logo': logo(olympiad),
                         'what': what, 'reg': reg, 'followed': lane['followed']})
        # Ориентир без месяца, но с числом («Предварительно 14.02.2027») на сетку
        # полос не попадает (`months_in_text` ищет месяц словом), а дата в нём есть:
        # показываем её строкой «предварительно», иначе событие пропадало молча.
        left = []
        for item in lane['undated']:
            event = item['event']
            if event.kind != 'results' and event.is_confirmed and event.date_start:
                # Подтверждённая дата за краем сетки сезона (финал IEO в августе):
                # строкой со своей датой, а не в «Даты пока не объявлены» (аудит 19.12).
                end = event.date_end or event.date_start
                if end < today:
                    past += 1
                    continue
                stage = stage_title(event.stage if getattr(event, 'stage_id', None) else None)
                reg = event.kind in ('registration_open', 'registration_close')
                what = ('Регистрация' + (' на ' + stage[:1].lower() + stage[1:] if stage else '')
                        if reg else (stage or 'Олимпиада'))
                if subject:
                    what += ', ' + subject.lower()
                rows.append({'start': event.date_start, 'date': _span(event.date_start, end),
                             'soft': False, 'hint': 'ожидается', 'olympiad': olympiad,
                             'name': display_name(olympiad), 'logo': logo(olympiad),
                             'what': what, 'reg': reg, 'followed': lane['followed']})
                continue
            exact = _text_day(event.approx_text) if event.kind != 'results' else None
            if exact is None:
                left.append(item)
                continue
            day, until = exact
            if day < today:
                past += 1
                continue
            stage = stage_title(event.stage if getattr(event, 'stage_id', None) else None)
            reg = event.kind in ('registration_open', 'registration_close')
            what = ('Регистрация' + (' на ' + stage[:1].lower() + stage[1:] if stage else '')
                    if reg else (stage or 'Олимпиада'))
            if subject:
                what += ', ' + subject.lower()
            rows.append({'start': day, 'date': ('до\u00a0' if until else '') + _day(day),
                         'soft': True, 'hint': 'предварительно', 'olympiad': olympiad,
                         'name': display_name(olympiad), 'logo': logo(olympiad),
                         'what': what, 'reg': reg, 'followed': lane['followed']})
        if not lane['bars'] and left and len(left) == len(lane['undated']):
            undated.append(_with_subject(olympiad))
    rows.sort(key=lambda r: (r['start'], r['soft'], r['name']))
    months = []
    for r in rows:
        title = '{} {}'.format(CAL_MONTH_FULL.get(r['start'].month, ''), r['start'].year)
        if not months or months[-1]['title'] != title:
            months.append({'title': title, 'rows': []})
        months[-1]['rows'].append(r)
    undated += [_with_subject(o) for o in season['without']]
    past_rows.sort(key=lambda r: (r['start'], r['name']))
    return {'months': months, 'past': past, 'undated': undated,
            'rows': rows, 'past_rows': past_rows}


def _text_day(text):
    """Первое число вида 05.02.2027 в ориентире: (дата, «по/до» перед ним)."""
    from .navigator import text_day
    return text_day(text)


def _with_subject(olympiad):
    _base, subject = profile_of(olympiad)
    name = display_name(olympiad)
    return '{} ({})'.format(name, subject.lower()) if subject else name


def calendar_ics(events, base):
    """Файл .ics с подтверждёнными датами: разовое добавление в календарь, не подписка.

    Только события с подтверждённой датой: «обычно в марте» в календаре
    человека выглядело бы как точная дата и подвело бы его.
    """
    import datetime

    def esc(text):
        return (str(text).replace('\\', '\\\\').replace(';', '\\;')
                .replace(',', '\\,').replace('\n', '\\n'))

    def fold(line):
        out, raw = [], line.encode('utf-8')
        while len(raw) > 73:
            cut = 73
            while (raw[cut] & 0xC0) == 0x80:   # не резать букву посередине
                cut -= 1
            out.append(raw[:cut].decode('utf-8'))
            raw = raw[cut:]
        out.append(raw.decode('utf-8'))
        return '\r\n '.join(out)

    stamp = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Weconomics//Olympiads//RU',
             'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', 'X-WR-CALNAME:Олимпиады по экономике']
    for e in events:
        if not (e.is_confirmed and e.date_start):
            continue
        end = (e.date_end or e.date_start) + datetime.timedelta(days=1)
        word = e.stage.name if e.stage_id and e.stage else e.get_kind_display()
        lines += ['BEGIN:VEVENT',
                  'UID:olymp-event-{}@weconomics'.format(e.pk),
                  'DTSTAMP:' + stamp,
                  'DTSTART;VALUE=DATE:' + e.date_start.strftime('%Y%m%d'),
                  'DTEND;VALUE=DATE:' + end.strftime('%Y%m%d'),
                  'SUMMARY:' + esc('{}, {}'.format(e.olympiad.name_short, word[:1].lower() + word[1:])),
                  'URL:{}olympiads/{}/'.format(base, e.olympiad.slug),
                  'END:VEVENT']
    lines.append('END:VCALENDAR')
    return '\r\n'.join(fold(line) for line in lines) + '\r\n'
