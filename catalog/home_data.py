"""Живые данные новой главной (макет home6, тред «Редизайн главной», 19.12.2026).

Главная рассказывает о трёх идеях сайта: «Решай», «Разбирайся», «Побеждай».
Всё, что на ней выглядит как факт (числа, даты, льготы, олимпиады), берётся
здесь из базы, а не пишется в шаблоне руками: иначе первая же правка банка
или справочника олимпиад разведёт главную с разделом, куда она ведёт.

⚠️ ДАТА БЕЗ ПОДТВЕРЖДЕНИЯ НЕ СТАНОВИТСЯ СЧЁТЧИКОМ. Обратный отсчёт строится
только по `OlympiadEvent` со статусом `confirmed` (то же правило, что в модели
и ленте «Ближайшие даты»). Нет подтверждённой даты, значит, на главной
честная строка «дата ещё не объявлена», а не число дней.
"""
from datetime import date

from olympiads.models import (
    Olympiad, OlympiadBenefit, OlympiadEvent, OlympiadVariant,
)
from problems.models import Problem

# Три олимпиады переключателя «Я готовлюсь к…». Порядок — порядок кнопок.
# Подпись кнопки — в дательном падеже, поэтому своя, а не `name_short`.
PICK = (
    ('vseros', 'ВсОШ'),
    ('vp', 'Высшей пробе'),
    ('mosh', 'МОШ'),
)

# Сколько льгот показать в блоке «Что даёт диплом»: дальше — ссылка в раздел.
BENEFITS_SHOWN = 5


def visible_problems():
    """Те же четыре признака, что у каталога (`problem_list`)."""
    return Problem.objects.filter(
        status=Problem.Status.PUBLISHED,
        needs_quality_review=False,
        hidden_pending_review=False,
        content_status=Problem.ContentStatus.OK,
    )


def counts():
    """Числа главы «Решай» (целые). Каждое проверяется ссылкой, на которую ведёт.

    «С решением» считается так же, как фильтр каталога `has_solution=1`:
    непустое решение, которое не ждёт проверки (`apply_solution_review`).
    """
    visible = visible_problems()
    with_solution = (visible.exclude(solution='')
                     .filter(solution_needs_review=False))
    return {
        'problems': visible.count(),
        'with_solution': with_solution.count(),
        # Как раздел олимпиад: заглушки не считаем (было 23 на главной при 20 в разделе, 19.12).
        'olympiads': Olympiad.objects.filter(is_published=True, is_placeholder=False).count(),
    }


def olympiad_names():
    """Короткие имена опубликованных олимпиад — бегущая строка блока олимпиад."""
    return list(Olympiad.objects.filter(is_published=True, is_placeholder=False)
                .order_by('-manual_rank', 'name_short')
                .values_list('name_short', flat=True))


def _benefit_label(b):
    if b.benefit_type == OlympiadBenefit.BenefitType.BVI:
        label = 'без вступительных'
    else:
        label = '100 баллов за экзамен'
    if b.who_gets == OlympiadBenefit.WhoGets.WINNERS:
        label += ', победителям'
    return label


def _next_stage(olympiad, today):
    """Ближайший тур с ПОДТВЕРЖДЁННОЙ датой, не раньше сегодняшнего дня."""
    return (OlympiadEvent.objects
            .filter(olympiad=olympiad, kind=OlympiadEvent.Kind.STAGE,
                    date_status=OlympiadEvent.DateStatus.CONFIRMED,
                    date_start__gte=today)
            .select_related('stage').order_by('date_start').first())


def _latest_variant(olympiad):
    """Свежий вариант с известным форматом — числа «тренажёра олимпиады»."""
    return (OlympiadVariant.objects
            .filter(olympiad=olympiad, problem_count__isnull=False,
                    max_score__isnull=False, duration_minutes__isnull=False)
            .order_by('-year', '-grade').first())


def _duration(minutes):
    hours, rest = divmod(minutes, 60)
    if not rest:
        return '%d ч' % hours
    if not hours:
        return '%d мин' % minutes
    return '%d ч %d мин' % (hours, rest)


def olympiad_cards(today=None):
    """Данные переключателя олимпиад: дата, льготы, тренажёр, точки на шкале.

    Возвращает список словарей в порядке `PICK`; олимпиаду, которой нет в
    справочнике или которая не опубликована, пропускает молча — кнопка
    без данных хуже, чем отсутствие кнопки.
    """
    today = today or date.today()
    by_slug = {o.slug: o for o in Olympiad.objects.filter(
        is_published=True, slug__in=[s for s, _ in PICK])}
    cards = []
    for slug, label in PICK:
        olympiad = by_slug.get(slug)
        if olympiad is None:
            continue
        stage = _next_stage(olympiad, today)
        benefits = list(
            OlympiadBenefit.objects
            .filter(olympiad=olympiad)
            .exclude(benefit_type=OlympiadBenefit.BenefitType.NONE)
            .select_related('program')
            .order_by('-admission_year', 'program__order')
        )
        if benefits:
            year = benefits[0].admission_year
            benefits = [b for b in benefits if b.admission_year == year]
        variant = _latest_variant(olympiad)
        card = {
            'slug': slug,
            'label': label,
            'name': olympiad.name_short,
            'url': '/olympiads/%s/' % slug,
            'gives': [{'who': b.program.university_short,
                       'what': _benefit_label(b)}
                      for b in benefits[:BENEFITS_SHOWN]],
            'gives_year': benefits[0].admission_year if benefits else None,
            'variant': None,
        }
        if stage is not None:
            name = stage.stage.name if stage.stage else 'Тур'
            card.update({
                'what': '%s через' % name,
                'days': (stage.date_start - today).days,
                'date': stage.date_start.isoformat(),
                'short': name,
            })
        else:
            card.update({'what': 'Следующий тур:', 'days': None,
                         'date': None, 'short': ''})
        if variant is not None:
            card['variant'] = {
                'tasks': variant.problem_count,
                'score': variant.max_score,
                'time': _duration(variant.duration_minutes),
                'year': variant.year,
            }
        cards.append(card)
    return cards


MONTHS_GENITIVE = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля',
                   'августа', 'сентября', 'октября', 'ноября', 'декабря')


def _when(start, end):
    """«26 января» или «5–15 февраля» / «28 января – 3 февраля»."""
    if not end or end == start:
        return '%d %s' % (start.day, MONTHS_GENITIVE[start.month - 1])
    if end.month == start.month:
        return '%d–%d %s' % (start.day, end.day, MONTHS_GENITIVE[end.month - 1])
    return '%d %s – %d %s' % (start.day, MONTHS_GENITIVE[start.month - 1],
                              end.day, MONTHS_GENITIVE[end.month - 1])


def timeline(today=None):
    """Точки шкалы сезона: подтверждённые туры трёх олимпиад на пять месяцев вперёд."""
    today = today or date.today()
    first = today.replace(day=1)
    month = first.month + 5
    horizon = first.replace(year=first.year + (month - 1) // 12, month=(month - 1) % 12 + 1)
    events = (OlympiadEvent.objects
              .filter(olympiad__slug__in=[s for s, _ in PICK],
                      olympiad__is_published=True,
                      kind=OlympiadEvent.Kind.STAGE,
                      date_status=OlympiadEvent.DateStatus.CONFIRMED,
                      date_start__gte=first, date_start__lt=horizon)
              .select_related('olympiad', 'stage').order_by('date_start'))
    return [{
        'slug': e.olympiad.slug,
        'start': e.date_start.isoformat(),
        'title': '%s, %s' % (e.olympiad.name_short,
                             (e.stage.name if e.stage else 'тур').lower()),
        'when': _when(e.date_start, e.date_end),
    } for e in events]


# ── Новости ─────────────────────────────────────────────────────────────────
# Новости олимпиадной экономики для блока «Новости Weconomics» (решение владельца
# 26.12.2026). Правило: каждая сверена с первоисточником, ссылка ведёт на него.
# Свежие сверху. `until` — последний день, когда новость ещё верна: после него
# карточка пропадает сама (регистрация закрылась, тур прошёл).
NEWS = (
    {'date': date(2026, 12, 24), 'until': date(2027, 2, 14), 'tag': 'МОШ',
     'title': 'Отбор МОШ проверен',
     'text': 'Предварительные результаты дистанционного этапа по экономике уже в личных '
             'кабинетах. Финал пройдёт 14 февраля.',
     'url': 'https://olimpiada.ru/news/35115', 'source': 'Олимпиада.ру'},
    {'date': date(2026, 12, 24), 'until': date(2027, 1, 18), 'tag': 'РАНХиГС',
     'title': 'Финал РАНХиГС по экономике 3 февраля',
     'text': 'Опубликовано расписание заключительного этапа. Прошедшим отбор нужно подать '
             'заявку до 18 января.',
     'url': 'https://www.ranepa.ru/olymp/', 'source': 'Сайт олимпиады'},
    {'date': date(2026, 12, 24), 'until': None, 'tag': 'DANO',
     'title': 'Подведены итоги DANO',
     'text': 'Опубликован рейтинг финалистов олимпиады по анализу данных с победителями '
             'и призёрами.',
     'url': 'https://olimpiada.ru/news/35118', 'source': 'Олимпиада.ру'},
    {'date': date(2026, 12, 2), 'until': None, 'tag': 'Льготы',
     'title': 'Без экзаменов только победители',
     'text': 'Подписан закон № 396-ФЗ. По олимпиадам из перечня, начиная с сезона 2026/27, '
             'без вступительных берут победителей. Призёрам остаются 100 баллов по предмету. '
             'Дипломы прошлых сезонов сохраняют прежние права.',
     'url': 'https://legalacts.ru/doc/federalnyi-zakon-ot-02122026-n-396-fz-o-vnesenii-izmenenii/',
     'source': 'Текст закона'},
    {'date': date(2026, 11, 30), 'until': date(2027, 3, 24), 'tag': 'ВсОШ',
     'title': 'Финал ВсОШ пройдёт в Москве',
     'text': 'Минпросвещения утвердило сроки: заключительный этап по экономике 17–24 марта. '
             'Региональный этап 26 января.',
     'url': 'https://olimpiada.ru/news/34927', 'source': 'Олимпиада.ру'},
    {'date': date(2026, 9, 28), 'until': date(2027, 8, 14), 'tag': 'IEO',
     'title': 'Международная олимпиада едет в Токио',
     'text': 'Утверждён регламент десятой IEO: олимпиада пройдёт в Японии с 6 по 14 августа '
             '2027 года.',
     'url': 'https://files.ieo-official.org/2027/AR_2027.pdf', 'source': 'Регламент IEO'},
    {'date': date(2026, 7, 19), 'until': None, 'tag': 'IEO',
     'title': 'Пять медалей сборной России',
     'text': 'На IEO 2026 в Шэньчжэне сборная взяла две серебряные и три бронзовые медали.',
     'url': 'https://www.mos.ru/news/item/173055073/', 'source': 'mos.ru'},
)


def news(today=None):
    """Действующие новости, свежие сверху, с датой словами («24 декабря 2026»)."""
    today = today or date.today()
    fresh = [n for n in NEWS if n['until'] is None or n['until'] >= today]
    return [dict(n, when='%d %s %d' % (n['date'].day, MONTHS_GENITIVE[n['date'].month - 1],
                                       n['date'].year))
            for n in sorted(fresh, key=lambda n: n['date'], reverse=True)]


# ── Соцсети ─────────────────────────────────────────────────────────────────
# Правило нуля: нет адреса — карточки нет вовсе (и сноски про Meta без Instagram).
# Раздел «Кто делает Weconomics» снят 19.12.2026 до хороших фото (решение
# владельца, тред «Редизайн главной»); вернуть — отдельной правкой с данными.
SOCIALS = (
    {'key': 'tg', 'label': 'Telegram', 'handle': '@weconomics_ru',
     'url': 'https://t.me/weconomics_ru',
     'about': 'Разборы задач, даты олимпиад, новости сайта'},
    {'key': 'tt', 'label': 'TikTok', 'handle': 'Weconomics',
     'url': 'https://www.tiktok.com/t/ZPL7h6mAn',
     'about': 'Экономика за минуту'},
    {'key': 'ig', 'label': 'Instagram', 'handle': '@weconomics.ai',
     'url': 'https://www.instagram.com/weconomics.ai/',
     'about': 'Задачи и жизнь команды'},
)


def socials():
    return [s for s in SOCIALS if s['url']]
