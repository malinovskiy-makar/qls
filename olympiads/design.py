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
    sections = [{'title': title, 'cards': buckets[code]}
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


# ── Страница олимпиады (макет Olympiad) ─────────────────────────────────

def _cell_chip(cell):
    if cell['grades_label']:
        return cell['grades_label']
    if len(cell['grades']) == 1:
        return '{} класс'.format(cell['grades'][0])
    return 'Все классы'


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

    tours = []
    for tour in cell['tours']:
        state = tour['state']
        tours.append(dict(tour, done=state['status'] == 'done',
                          started=state['status'] == 'started',
                          hours=_hours(tour['minutes'])))
    title = '{} {}, {}'.format(grid['name'].split(' (')[0], row['label'],
                               _cell_chip(cell).lower() if cell['grades_label'] else _cell_chip(cell))
    trainer = olympiad.slug == 'vp' and grid['code'] in ('qual', 'q', 'q2')
    return {
        'grid': grid, 'row': row, 'cell': cell, 'tours': tours,
        'title': title,
        'meta': '{}{}'.format(cell['tasks_label'],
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
    flow = []
    for s in summary:
        event = s['event']
        if event is not None and event.is_confirmed:
            when = event.display_date
        elif s['when']:
            when = s['when']
        elif event is not None:
            when = event.status_word
        else:
            when = ''
        flow.append({
            'n': s['number'], 'name': s['title'].replace(' этап', '').split(' (')[0],
            'when': when[:1].upper() + when[1:],
            'soft': event is not None and not event.is_confirmed and not s['passed'],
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
    if level and getattr(level, 'level', None):
        return '{} уровень перечня'.format({1: 'I', 2: 'II', 3: 'III'}.get(level.level, level.level))
    if olympiad.kind == Olympiad.Kind.INTERNATIONAL:
        return 'Международная'
    return 'Вне перечня'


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
                   'max': last['max_value'], 'grade': grades[0]}
    out['gap'] = out['pct'] - last['pct']
    out['bars'] = [{'year': c['year'], 'pct': c['pct'], 'h': max(6, round(c['pct'] * 1.6)),
                    'v': c['value'], 'max': c['max_value']} for c in cells]
    out['me_h'] = round(out['pct'] * 1.6)
    return out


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
    rows, past, undated = [], 0, []
    for lane in season['lanes']:
        olympiad = lane['olympiad']
        _base, subject = profile_of(olympiad)
        for bar in lane['bars']:
            event = bar['events'][0]
            if event.kind == 'results':
                continue
            reg = len(bar['events']) == 2 or event.kind in ('registration_open', 'registration_close')
            soft = bar['kind'] != 'ok'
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
                if end < today:
                    past += 1
                    continue
                if event.kind == 'registration_close' or start < today:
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
            rows.append({'start': key, 'date': date, 'soft': soft, 'hint': hint, 'olympiad': olympiad,
                         'name': display_name(olympiad), 'logo': logo(olympiad),
                         'what': what, 'reg': reg, 'followed': lane['followed']})
        if not lane['bars'] and lane['undated']:
            undated.append(_with_subject(olympiad))
    rows.sort(key=lambda r: (r['start'], r['soft'], r['name']))
    months = []
    for r in rows:
        title = '{} {}'.format(CAL_MONTH_FULL.get(r['start'].month, ''), r['start'].year)
        if not months or months[-1]['title'] != title:
            months.append({'title': title, 'rows': []})
        months[-1]['rows'].append(r)
    undated += [_with_subject(o) for o in season['without']]
    return {'months': months, 'past': past, 'undated': undated,
            'rows': rows}


def _text_day(text):
    """Первое число вида 05.02.2027 в ориентире: (дата, «по/до» перед ним)."""
    import datetime
    import re
    m = re.search(r'(?:(по|до)\s+)?(\d{1,2})\.(\d{2})\.(\d{4})', text or '')
    if not m:
        return None
    try:
        return datetime.date(int(m.group(4)), int(m.group(3)), int(m.group(2))), bool(m.group(1))
    except ValueError:
        return None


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
