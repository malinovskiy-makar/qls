"""Мелкие фильтры экранов раздела «Олимпиады» (ночь 30.10)."""
from django import template

register = template.Library()


@register.filter
def ru_plural(value, forms):
    """24|ru_plural:"событие,события,событий" → «события».

    Раньше в шаблонах стояло «== 1 / < 5 / иначе», и выходило «24 событий»,
    «21 листов»: русскому нужны остатки от 10 и 100, а не сравнение с пятью.
    """
    from decimal import Decimal, InvalidOperation

    from olympiads.navigator import plural
    one, few, many = forms.split(',')
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ''
    if number != number.to_integral_value():
        return few  # «1,5 балла», «0,5 балла»: у дробного числа — родительный единственного
    return plural(int(number), one, few, many)


_SERVICE_TITLE = None


@register.filter
def task_title(value):
    """Название задания для тура — без служебных и оборванных строк.

    Аудит 16.12 (п. 18): вместо названий шли «Задание», служебное
    «ВсОШ, регион 2022/2023. Тест 4.1 (10, 11 класс)» и обрывки на переносе
    «…действует прогрес-». Текст задачи не трогаем (ADR 0005) — только не
    показываем такое как название: пусто → шаблон пишет «Задание N».
    """
    import re
    global _SERVICE_TITLE
    if _SERVICE_TITLE is None:
        _SERVICE_TITLE = re.compile(
            r'^(всош|всерос\w*|вп|высшая проба|мош|олимпиада)\b.*\b(19|20)\d\d\s*/\s*(19|20)?\d\d',
            re.IGNORECASE)
    title = (value or '').strip()
    if title.lower().rstrip('.') in ('', 'задание', 'задача'):
        return ''
    if _SERVICE_TITLE.search(title):
        return ''
    if re.search(r'\w-$', title):
        # Оборвано на переносе: последнее неполное слово убираем, ставим «…».
        title = re.sub(r'\s*\S+-$', '', title).rstrip(' ,;:') + '…'
    return title


@register.filter
def roman(value):
    """1 → «I»: уровень перечня везде пишется римской цифрой (аудит 16.12 —
    в шапке олимпиады стояло «1 уровень», а в карточке ниже «I уровень»)."""
    from olympiads.navigator import ROMAN
    return ROMAN.get(value, value)


@register.filter
def nbsp_int(value):
    """2671 → «2 671» с неразрывным пробелом: число не рвётся между строк."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return value
    return '{:,}'.format(number).replace(',', ' ')


@register.filter
def score(value):
    """34.0 → «34», 34.5 → «34,5»; None → пусто."""
    from olympiads.navigator import _fmt
    return _fmt(value)


@register.filter
def of_max(value):
    """« из 48» к баллу; максимум неизвестен (None) — пусто (день 30.10, У4)."""
    if value is None or value == '':
        return ''
    from olympiads.navigator import _fmt
    return ' из ' + _fmt(value)


@register.filter
def points_label(value):
    """12 → «12 баллов», 1 → «1 балл», 3 → «3 балла»; None → пусто (У4)."""
    if value is None or value == '':
        return ''
    from olympiads.navigator import _fmt, plural
    whole = float(value)
    word = plural(int(whole), 'балл', 'балла', 'баллов') if whole.is_integer() else 'балла'
    return '{}\u00a0{}'.format(_fmt(value), word)


@register.filter
def get_item(mapping, key):
    """`{{ row.by_grade|get_item:view.grade }}` — словарь по ключу в шаблоне."""
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def prev_number(rows, index):
    """Номер задания перед строкой `index` (счёт с 1): «← Задание 5»."""
    return _number(rows, int(index) - 2)


@register.filter
def next_number(rows, index):
    """Номер задания после строки `index` (счёт с 1): «Задание 7 →»."""
    return _number(rows, int(index))


def _number(rows, position):
    if 0 <= position < len(rows):
        return rows[position]['number']
    return ''


@register.simple_tag
def o2_on():
    """Включён ли новый стиль раздела (флаг OLYMPIADS_V2, olympiads/design.py)."""
    from olympiads import design
    return design.enabled()


@register.filter
def nodots(value):
    """Новый раздел: «решения нет · 0» → «решения нет, 0» (точка-разделитель в тексте запрещена)."""
    from olympiads.design import enabled, no_dots
    return no_dots(str(value)) if value and enabled() else value


@register.simple_tag
def o2_sep():
    """Разделитель частей строки: в новом разделе запятая, в старом «·»."""
    from olympiads.design import enabled
    return ', ' if enabled() else ' · '


@register.filter
def opt_letter(counter):
    """Буква варианта ответа по номеру: 1 → А, 2 → Б (как на холсте Take)."""
    letters = 'АБВГДЕЖЗИКЛМН'
    try:
        return letters[int(counter) - 1]
    except (ValueError, IndexError):
        return str(counter)


@register.filter
def opt_text(value):
    """Текст варианта без концевых «;» и «.»: в условии варианты шли
    перечислением, на экране это отдельные кнопки (решение 09.12: такие
    концы потерей текста не считаются). Данные не меняются — только показ."""
    import re
    text = (value or '').rstrip()
    while text and text[-1] in ';,':
        text = text[:-1].rstrip()
    # Точку снимаем, кроме многоточия и сокращения («и т. д.»).
    if text.endswith('.') and not text.endswith('..') and not re.search(r'(^|\s)\w\.$', text):
        text = text[:-1].rstrip()
    return text
