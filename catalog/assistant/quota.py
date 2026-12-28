"""Лимиты единого помощника на аккаунт (20.12.2026).

Счёт идёт по журналу `ChatTurn` (входы `home` и `card`): засчитываются только
ответы модели без ошибки и не от подменного поставщика `fake`. Справка, поиск,
отказы, тур и технический сбой квоту не тратят. Сутки и месяц по Москве.

Распознавание фото (`kind='vision'`) отмечает `note()`: строка журнала с режимом
`vision`, она идёт в свои лимиты фото и в тяжёлые. В новом движке фото это реплика, с которой
впервые ушли страницы (`ChatTurn.attachment`): одна работа до десяти страниц — одно фото.
"""
from contextlib import contextmanager
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from . import policy

MSK = ZoneInfo('Europe/Moscow')
SURFACES = ('home', 'card', 'board')
#: Ответы модели, которые тратят квоту.
COUNTED = policy.MODEL_MODES + ('olympiad', 'talk')
#: Тяжёлые: полный разбор, проверка, спор и распознавание фото.
HEAVY = ('solve', 'check', 'dispute')
VISION = 'vision'
BUSY_SECONDS = 150

DAY_TEXT = ('На сегодня запросы закончились, новые появятся в 00:00 по Москве. '
            'Поиск задач и справка работают.')
MONTH_TEXT = ('Запросы на этот месяц закончились, новые появятся 1 числа в 00:00 по Москве. '
              'Поиск задач и справка работают.')
HEAVY_TEXT = ('Полные разборы и проверки на сегодня закончились, новые появятся в 00:00 по '
              'Москве. Подсказки и объяснения пока работают.')
VISION_DAY_TEXT = ('Фото на сегодня уже распознано, следующее можно прислать после 00:00 по '
                   'Москве. Перепиши строку текстом.')
VISION_MONTH_TEXT = 'Распознавание фото на этот месяц закончилось. Перепиши строку текстом.'
PHOTO_DAY_TEXT = ('Работа с фото на сегодня уже была, следующую можно прислать после 00:00 по Москве. '
                  'Вопросы текстом работают.')
PHOTO_MONTH_TEXT = 'Работы с фото на этот месяц закончились. Вопросы текстом работают.'
MINUTE_TEXT = 'Слишком много вопросов подряд. Подожди минуту и спроси снова.'
BUSY_TEXT = 'Ещё готовлю ответ на прошлый вопрос. Дождись его и спроси снова.'


class Limited(Exception):
    """Отказ по лимиту: текст человеческий, `reason` для журнала и тестов."""

    def __init__(self, text, reason):
        super().__init__(text)
        self.reason = reason


def _now():
    return timezone.now()


def _limit(name, default):
    return int(getattr(settings, name, default))


def limits():
    return {'day': _limit('ASSISTANT_DAY_LIMIT', 10),
            'month': _limit('ASSISTANT_MONTH_LIMIT', 100),
            'heavy': _limit('ASSISTANT_HEAVY_DAY_LIMIT', 3),
            'vision_day': _limit('ASSISTANT_VISION_DAY_LIMIT', 1),
            'vision_month': _limit('ASSISTANT_VISION_MONTH_LIMIT', 10),
            'minute': _limit('ASSISTANT_PER_MINUTE', 5)}


def _bounds(now):
    """Начало суток и месяца по Москве."""
    local = timezone.localtime(now, MSK)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return day, day.replace(day=1)


def counts(row):
    """Тратит ли эта реплика квоту (по полям в памяти, ещё до записи)."""
    return (row.surface in SURFACES and not row.error and row.provider != 'fake'
            and row.effective_mode in COUNTED + (VISION,))


def used(user, now=None):
    """Сколько потрачено: сутки, месяц, тяжёлые, фото, последняя минута."""
    from problems.models_platform import ChatTurn

    now = now or _now()
    day, month = _bounds(now)
    rows = (ChatTurn.objects.filter(user=user, surface__in=SURFACES, error='',
                                    effective_mode__in=COUNTED + (VISION,))
            .exclude(provider='fake').filter(created_at__gte=min(month, now - timedelta(minutes=1))))
    text = Q(effective_mode__in=COUNTED)
    photo = Q(effective_mode=VISION) | Q(attachment__isnull=False)
    return rows.aggregate(
        day=Count('pk', filter=text & Q(created_at__gte=day)),
        month=Count('pk', filter=text & Q(created_at__gte=month)),
        heavy=Count('pk', filter=Q(effective_mode__in=HEAVY + (VISION,), created_at__gte=day)),
        vision_day=Count('pk', filter=photo & Q(created_at__gte=day)),
        vision_month=Count('pk', filter=photo & Q(created_at__gte=month)),
        minute=Count('pk', filter=Q(created_at__gte=now - timedelta(minutes=1))))


def state(user, pending=None, now=None):
    """Остаток для ответа и экрана. `pending` — реплика, ещё не записанная с режимом."""
    lim = limits()
    got = used(user, now)
    if pending is not None and counts(pending):
        vision = pending.effective_mode == VISION
        got['day'] += 0 if vision else 1
        got['month'] += 0 if vision else 1
        got['heavy'] += 1 if (vision or pending.effective_mode in HEAVY) else 0
        photo = 1 if vision or pending.attachment_id else 0
        got['vision_day'] += photo
        got['vision_month'] += photo
    left = {k: max(0, lim[k] - got[k]) for k in lim}
    # Число на экране одно (22.12.2026): сколько ещё ответов человек получит сегодня. Общий
    # суточный предел сайта на ИИ и месяц могут кончиться раньше дневного лимита помощника.
    from problems.ai import core

    left['day'] = min(left['day'], left['month'], core.remaining_today(user))
    return {'day_left': left['day'], 'day_limit': lim['day'],
            'month_left': left['month'], 'month_limit': lim['month'],
            'heavy_left': left['heavy'], 'heavy_limit': lim['heavy'],
            'vision_day_left': left['vision_day'], 'vision_month_left': left['vision_month']}


def check(user, kind='text', mode='', photo=False):
    """Можно ли звать модель сейчас. Нет — `Limited` с текстом для ученика.

    `photo` — с репликой впервые идут страницы (новый движок).
    """
    lim = limits()
    got = used(user)
    if got['minute'] >= lim['minute']:
        raise Limited(MINUTE_TEXT, 'minute')
    if kind == VISION:
        if got['vision_month'] >= lim['vision_month']:
            raise Limited(VISION_MONTH_TEXT, 'vision_month')
        if got['vision_day'] >= lim['vision_day']:
            raise Limited(VISION_DAY_TEXT, 'vision_day')
        if got['heavy'] >= lim['heavy']:
            raise Limited(HEAVY_TEXT, 'heavy')
        return
    if got['month'] >= lim['month']:
        raise Limited(MONTH_TEXT, 'month')
    if got['day'] >= lim['day']:
        raise Limited(DAY_TEXT, 'day')
    if mode in HEAVY and got['heavy'] >= lim['heavy']:
        raise Limited(HEAVY_TEXT, 'heavy')
    if photo and got['vision_month'] >= lim['vision_month']:
        raise Limited(PHOTO_MONTH_TEXT, 'vision_month')
    if photo and got['vision_day'] >= lim['vision_day']:
        raise Limited(PHOTO_DAY_TEXT, 'vision_day')


def note(user, kind=VISION, provider='', model='', error=''):
    """Отметить распознавание фото в журнале: так оно попадёт в лимиты.

    Вызывать после вызова модели зрения; сбой (`error`) квоту не тратит. Без задачи
    и без ветки: пустая строка не должна попасть в ленту карточки и в историю.
    """
    from problems.models_platform import ChatTurn

    return ChatTurn.objects.create(user=user, surface='card',
                                   effective_mode=kind, provider=provider[:20],
                                   model=model[:80], error=error[:500])


@contextmanager
def busy(user):
    """Не больше одного запроса к модели от человека разом."""
    key = 'assistant:busy:%s' % user.pk
    if not cache.add(key, 1, BUSY_SECONDS):
        raise Limited(BUSY_TEXT, 'busy')
    try:
        yield
    finally:
        cache.delete(key)
