"""Месячный предел денег на ИИ: резерв до вызова, закрытие после (ADR 0182).

Два предела, оба проверяются ДО отправки:
* общий предел ПРОЕКТА (`ASSISTANT_MONTH_CAP_RUB`, 10 000 ₽) — весь журнал
  расхода `AiUsageLog` за месяц, любые работы (чат, проверка, поиск…), плюс
  открытые резервы;
* доля помощника (`ASSISTANT_SHARE_RUB`) — только работа `assistant`.

Новый вызов резервирует ВЕРХНЮЮ оценку своей цены по фактической длине
запроса (системные блоки + данные) и потолку ответа. Цена модели неизвестна —
отказ: нулевая цена в журнале пробила бы предел незаметно. Обрыв после
отправки оставляет резерв открытым (`unsettled`) до сверки с поставщиком.
На PostgreSQL резерв ставится под транзакционной блокировкой: две вкладки на
остатке денег не пройдут обе. Ученик не платит ничего (ASSISTANT_BILLING=0).
"""
from decimal import Decimal

from django.conf import settings
from django.db import connection, models, transaction
from django.utils import timezone

PROFILE = 'assistant'
#: Работы, которые входят в долю помощника: ответы модели и поиск по интернету (web.py).
SHARE_KINDS = (PROFILE, 'assistant_web')
LOCK_KEY = 820_2026_12  # любой постоянный номер блокировки
#: Сколько токенов даёт один знак в худшем случае (кириллица, формулы).
TOKENS_PER_CHAR = Decimal('0.6')
#: Повторы на стороне поставщика и рассуждение сверх ответа — запас.
OVERHEAD = Decimal('1.25')


class OverBudget(Exception):
    pass


class UnknownPrice(Exception):
    pass


def _usd(rub):
    rate = Decimal(str(getattr(settings, 'ASSISTANT_RUB_PER_USD', 100)))
    return (Decimal(str(rub)) / rate).quantize(Decimal('0.000001'))


def cap_usd():
    """Общий предел проекта в долларах."""
    return _usd(getattr(settings, 'ASSISTANT_MONTH_CAP_RUB', 10000))


def share_usd():
    return _usd(getattr(settings, 'ASSISTANT_SHARE_RUB', 6000))


def is_free(provider_name):
    """Подменный поставщик денег не тратит и в общий учёт не идёт."""
    return provider_name == 'fake'


def upper_cost(model, max_tokens, input_chars):
    """Верхняя оценка цены вызова; UnknownPrice, если цены модели нет."""
    row = getattr(settings, 'AI_PRICES', {}).get(model)
    if not row:
        raise UnknownPrice(model)
    price_in, price_out = Decimal(str(row[0])), Decimal(str(row[-1]))
    tokens_in = (Decimal(input_chars) * TOKENS_PER_CHAR).to_integral_value() + 50
    cost = (price_in * tokens_in + price_out * Decimal(max_tokens)) / Decimal(10 ** 6)
    return (cost * OVERHEAD).quantize(Decimal('0.000001'))


def _month_start():
    return timezone.localtime(timezone.now()).replace(day=1, hour=0, minute=0, second=0,
                                                      microsecond=0)


def spent_month(kind=None):
    """Потрачено за месяц: журнал расхода (все работы или одна) + открытые резервы."""
    from problems.models import AiUsageLog, AssistantReservation

    logged = AiUsageLog.objects.filter(created_at__gte=_month_start()).exclude(provider='fake')
    if kind:
        logged = logged.filter(kind__in=SHARE_KINDS if kind == PROFILE else (kind,))
    logged = logged.aggregate(s=models.Sum('cost_usd'))['s'] or 0
    held = AssistantReservation.objects.filter(closed=False).aggregate(
        s=models.Sum('reserved_usd'))['s'] or 0
    return Decimal(logged) + Decimal(held)


def reserve(model, max_tokens, input_chars, turn=None):
    """Резерв под один вызов или OverBudget/UnknownPrice. Потом — close()."""
    return hold(upper_cost(model, max_tokens, input_chars), turn=turn)


def hold(amount, turn=None):
    """Резерв известной суммы (поиск по интернету: цена за вызов, а не за токены)."""
    from problems.models import AssistantReservation

    amount = Decimal(str(amount))
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cur:
                cur.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_KEY])
        if spent_month() + amount > cap_usd() or spent_month(PROFILE) + amount > share_usd():
            raise OverBudget()
        return AssistantReservation.objects.create(reserved_usd=amount, turn=turn)


def close(reservation, settled=True):
    """Исход известен — резерв снят. Неизвестен — остаётся удержанным до сверки."""
    if reservation is None or reservation.closed:
        return
    if settled:
        reservation.closed = True
        reservation.save(update_fields=['closed'])
    else:
        reservation.unsettled = True
        reservation.save(update_fields=['unsettled'])
