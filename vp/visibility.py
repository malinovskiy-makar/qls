"""Какие варианты видны в разделе — ЕДИНСТВЕННОЕ правило (решение владельца 24.10.2026).

Видны опубликованные варианты туров из `config.VISIBLE_TOURS`. Все экраны и карта сайта
спрашивают здесь: посадочная, экран вариантов, таблица лучших попыток, sitemap, интро и
старт. Скрытый тур не удалён: попытки, ответы и разборы `/vp/r/<код>/` живут как
раньше, начатая попытка доступна владельцу по коду до сдачи (доступ к попытке —
`views._get_attempt`, он видимость не спрашивает НАМЕРЕННО).
"""
from functools import wraps

from django.conf import settings
from django.http import Http404

from vp import config
from vp.models import VPVariant


def section_public():
    """Открыт ли раздел посетителям (флаг `VP_SECTION_PUBLIC`, 16.12.2026)."""
    return getattr(settings, 'VP_SECTION_PUBLIC', True)


def section_open_for(request):
    user = getattr(request, 'user', None)
    return section_public() or bool(user and user.is_authenticated and user.is_staff)


def section_gate(view):
    """Экран раздела: при выключенном разделе посетителю — 404, персоналу — как есть."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not section_open_for(request):
            raise Http404('Раздел скрыт')
        return view(request, *args, **kwargs)
    return wrapped


def visible_variants():
    """Опубликованные варианты видимых туров (запрос)."""
    return VPVariant.objects.filter(is_published=True, tour__in=config.VISIBLE_TOURS)


def tour_visible(tour):
    """Виден ли тур в разделе (иначе его попытки — архив)."""
    return tour in config.VISIBLE_TOURS


def is_visible(variant):
    return variant.is_published and variant.tour in config.VISIBLE_TOURS


def variants_for(request):
    """Что можно открыть по слагу: всем — видимые; персоналу — всё, включая черновики и
    скрытые туры (проверить до выпуска, посмотреть архив)."""
    if request.user.is_authenticated and request.user.is_staff:
        return VPVariant.objects.all()
    return visible_variants()
