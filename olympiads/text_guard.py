"""Механический сторож правки задачи пакета олимпиад (добивка 31.10, Д6–Д9).

Правка текста задачи в этих этапах — только одно из трёх: вырезание куска,
который уже есть в тексте; выбор одной из двух существующих редакций;
перенос существующего текста между полями (условие ↔ пункт ↔ ответ). Новые
слова и числа запрещены; исключение — ключ теста и варианты, прочитанные из
исходного PDF (тогда PDF передаётся в `source`).

`violations(before, after, source='')` — список нарушений (пусто — правку
можно применять):

- каждое слово результата есть в тексте «до» (или в `source`);
- набор чисел результата ⊆ набора чисел «до» (или `source`);
- в каждом изменённом поле число `$` чётное и скобки парные — если они были
  такими до правки (сломанное до правки сторож не чинит, но и не даёт сломать);
- метки рисунков `[[FIGURE:…]]` не потерялись ни одна.

`before` и `after` — словари «поле → текст» (условие, пункты, ответ…); поля
можно назвать как угодно, сравнивается всё вместе: перенос между полями —
не нарушение.
"""
import collections
import re

_WORD = re.compile(r'[A-Za-zА-Яа-яЁё]+')
_NUMBER = re.compile(r'\d+(?:[.,]\d+)*')
_FIGURE = re.compile(r'\[\[FIGURE:[0-9a-fA-F]+\]\]')
_PAIRS = {')': '(', ']': '[', '}': '{'}


def words(text):
    return {w.lower().replace('ё', 'е') for w in _WORD.findall(_FIGURE.sub(' ', text or ''))}


def numbers(text):
    """Числа как записаны, без различия «,» и «.» и без пробелов-разделителей тысяч."""
    text = re.sub(r'(?<=\d)[ \u00a0\u202f](?=\d{3}\b)', '', _FIGURE.sub(' ', text or ''))
    return {n.replace(',', '.') for n in _NUMBER.findall(text)}


def _balanced(text):
    stack = []
    for ch in re.sub(r'\\[{}()\[\]]|\$\$', '', text or ''):
        if ch in '([{':
            stack.append(ch)
        elif ch in _PAIRS:
            if not stack or stack.pop() != _PAIRS[ch]:
                return False
    return not stack


def _dollars_even(text):
    return (text or '').replace('\\$', '').count('$') % 2 == 0


def violations(before, after, source=''):
    """Нарушения правки: [] — правка чистая. Тексты — словари «поле → текст»."""
    old = ' \n'.join(v or '' for v in before.values())
    new = ' \n'.join(v or '' for v in after.values())
    allowed = old + ' \n' + (source or '')
    found = []
    extra = words(new) - words(allowed)
    if extra:
        found.append('новые слова: ' + ', '.join(sorted(extra)[:8]))
    extra = numbers(new) - numbers(allowed)
    if extra:
        found.append('новые числа: ' + ', '.join(sorted(extra)[:8]))
    lost = collections.Counter(_FIGURE.findall(old)) - collections.Counter(_FIGURE.findall(new))
    if lost:
        found.append('потеряна метка рисунка')
    for field, text in after.items():
        was = before.get(field)
        if text == was:
            continue
        if not _dollars_even(text) and (was is None or _dollars_even(was)):
            found.append('нечётное число $ в поле {}'.format(field))
        if not _balanced(text) and (was is None or _balanced(was)):
            found.append('непарные скобки в поле {}'.format(field))
    return found
