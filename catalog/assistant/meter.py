"""Месячный потолок пилота: резерв до вызова, закрытие после (ADR 0182).

Потрачено = журнал расхода `AiUsageLog` (работа `assistant`) с начала
месяца + открытые резервы. Новый вызов резервирует ВЕРХНЮЮ оценку своей
цены; не помещается — отказ без вызова. На PostgreSQL резерв ставится под
транзакционной блокировкой: две вкладки на остатке денег не пройдут обе.
Ученик не платит ничего (ASSISTANT_BILLING выключен) — это потолок сайта.
"""
from decimal import Decimal

from django.conf import settings
from django.db import connection, models, transaction
from django.utils import timezone

PROFILE = 'assistant'
LOCK_KEY = 820_2026_12  # любой постоянный номер блокировки
#: Грубая верхняя оценка входа: системные блоки + условие + история.
INPUT_TOKENS_CAP = 8000


class OverBudget(Exception):
    pass


def cap_usd():
    rub = Decimal(str(getattr(settings, 'ASSISTANT_MONTH_CAP_RUB', 10000)))
    rate = Decimal(str(getattr(settings, 'ASSISTANT_RUB_PER_USD', 100)))
    return (rub / rate).quantize(Decimal('0.000001'))


def upper_cost(model, max_tokens, input_tokens=INPUT_TOKENS_CAP):
    prices = getattr(settings, 'AI_PRICES', {})
    row = prices.get(model)
    if not row:
        # Нет цены — считаем дорого: лучше отказать, чем пробить потолок.
        row = (5.0, 25.0)
    price_in, price_out = Decimal(str(row[0])), Decimal(str(row[-1]))
    return ((price_in * input_tokens + price_out * max_tokens) / Decimal(10 ** 6)
            ).quantize(Decimal('0.000001'))


def spent_month():
    from problems.models import AiUsageLog, AssistantReservation

    start = timezone.localtime(timezone.now()).replace(day=1, hour=0, minute=0, second=0,
                                                       microsecond=0)
    logged = AiUsageLog.objects.filter(kind=PROFILE, created_at__gte=start).aggregate(
        s=models.Sum('cost_usd'))['s'] or 0
    held = AssistantReservation.objects.filter(closed=False).aggregate(
        s=models.Sum('reserved_usd'))['s'] or 0
    return Decimal(logged) + Decimal(held)


def reserve(model, max_tokens, turn=None):
    """Резерв под один вызов или OverBudget. Вернуть объект — потом close()."""
    from problems.models import AssistantReservation

    amount = upper_cost(model, max_tokens)
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cur:
                cur.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK_KEY])
        if spent_month() + amount > cap_usd():
            raise OverBudget()
        return AssistantReservation.objects.create(reserved_usd=amount, turn=turn)


def close(reservation):
    if reservation is not None and not reservation.closed:
        reservation.closed = True
        reservation.save(update_fields=['closed'])
