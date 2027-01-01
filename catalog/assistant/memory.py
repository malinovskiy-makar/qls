"""Память помощника об ученике (решение владельца 28.12.2026, ADR 0185).

Заметку пишет модель инструментом `remember` со слов самого ученика: класс, к чему готовится, что даётся трудно,
как удобнее объяснять. Сервер решает, можно ли её сохранить: одна короткая фраза без имён, контактов и ссылок.
В следующих разговорах заметки приходят модели в состоянии сервера (`student_memory`). Ученик может спросить, что
помощник о нём помнит, и попросить забыть: инструмент `forget`. Отзыв согласия на помощника и удаление аккаунта
стирают заметки вместе с диалогами (`problems/erasure.py`), срок хранения общий (`problems/retention.py`).

⚠️ Поля профиля сюда не попадают и модели не уходят: это по-прежнему запрещено (CLAUDE.md, P0).
"""
import re

from django.conf import settings

from . import library

KEEP = 20          # заметок на ученика: новая вытесняет самую старую
SHOWN = 12         # столько последних уходит модели
MIN, MAX = 8, 200
#: Контакты, ссылки и документы: такое не запоминаем, даже если ученик сам написал.
_PRIVATE = re.compile(r'@\w|https?://|www\.|\b\w+\.(?:ru|com|org|net)\b|\+?\d[\d\s()-]{8,}\d|'
                      r'паспорт|снилс|\bинн\b|адрес|телефон|почт[аыеу]\b|пароль|логин|telegram|телеграм|\bвк\b|vk\.', re.I)
#: «Зовут Маша», «Иванова Мария»: имя не нужно, чтобы помогать с задачами.
_NAME = re.compile(r'(?i:зовут|\bимя\b|фамили)|[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\b')
_OLYMPIADS = re.compile(r'высш\w+\s+проб\w*|московск\w+\s+олимпиад\w*|всероссийск\w+\s+олимпиад\w*|ломоносов\w*', re.I)
#: Оценки человека и здоровье: не дело помощника.
_JUDGE = re.compile(r'ленив|глуп|туп|слаб\w* ученик|диагноз|болезн|болеет|инвалид|депресс|национальност|религиозн', re.I)


class Refused(Exception):
    """Заметку не сохраняем: текст для модели."""


def enabled():
    return bool(getattr(settings, 'ASSISTANT_MEMORY', False))


def clean(text):
    """Заметка в принятом виде или Refused."""
    text = re.sub(r'\s+', ' ', str(text or '')).strip().rstrip('.')
    if not MIN <= len(text) <= MAX:
        raise Refused('Заметка должна быть одной короткой фразой, от %d до %d знаков.' % (MIN, MAX))
    bare = _OLYMPIADS.sub(' ', text)             # «Высшая Проба» и «Сибириада» это не имя человека
    if _PRIVATE.search(text) or _NAME.search(bare):
        raise Refused('Имена, контакты, ссылки и документы не запоминаем. Запиши только то, что нужно для учёбы.')
    if _JUDGE.search(text):
        raise Refused('Оценки человека и здоровье не запоминаем. Запиши факт об учёбе: тему, цель, класс.')
    return text


def notes(user, limit=SHOWN):
    """Последние заметки об ученике, старые первыми: [{'id', 'note', 'since'}]."""
    if not enabled() or not getattr(user, 'is_authenticated', False):
        return []
    from problems.models_platform import AssistantNote
    rows = list(AssistantNote.objects.filter(user=user).order_by('-pk')[:limit])
    return [{'id': r.pk, 'note': r.text, 'since': r.created_at.strftime('%d.%m.%Y')} for r in reversed(rows)]


def add(user, text, turn=None):
    """Сохранить заметку. Повтор теми же словами в другом порядке заменяет прежнюю."""
    from problems.models_platform import AssistantNote
    text = clean(text)
    new = set(library.roots(text))
    for row in AssistantNote.objects.filter(user=user):
        if new and new == set(library.roots(row.text)):
            row.delete()
    AssistantNote.objects.create(user=user, text=text, turn=turn)
    extra = list(AssistantNote.objects.filter(user=user).order_by('-pk').values_list('pk', flat=True)[KEEP:])
    if extra:
        AssistantNote.objects.filter(pk__in=extra).delete()
    return text


def forget(user, ids=None):
    """Стереть заметки по номерам или все. Возвращает, сколько стёрто."""
    from problems.models_platform import AssistantNote
    rows = AssistantNote.objects.filter(user=user)
    if ids is not None:
        rows = rows.filter(pk__in=[int(i) for i in ids if re.fullmatch(r'[0-9]{1,18}', str(i))])
    return rows.delete()[0]
