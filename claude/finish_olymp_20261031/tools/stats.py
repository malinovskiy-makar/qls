"""Прибор добивки 31.10: инварианты и таблица причин «под вопросом».

    ./venv313/bin/python manage.py shell --settings=config.settings_olympiads_screens \
        < claude/finish_olymp_20261031/tools/stats.py

Печатает JSON: позиции «под вопросом» (и задачи), задачи S4 с текстом пунктов
в условии, видимые «(отмечено)», причины с числами позиций, тесты с ключом.
"""
import collections
import json

from olympiads import bank_fix as bf
from olympiads.management.commands.extract_marked_answers import visible_marks
from olympiads.management.commands.split_statement_parts import parts_inside
from olympiads.models import OlympiadVariantItem as Item

editable = bf.editable_ids()
items = Item.objects.filter(excluded=False)
flagged = items.filter(quality=Item.Quality.FLAGGED)
reasons = collections.Counter()
for rs in flagged.values_list('quality_reasons', flat=True):
    for r in rs or []:
        reasons[r] += 1
out = {
    'items': items.count(),
    'items_flagged': flagged.count(),
    'problems_flagged': flagged.values('problem_id').distinct().count(),
    'items_flagged_all_incl_excluded': Item.objects.filter(quality=Item.Quality.FLAGGED).count(),
    'parts_inside': parts_inside(editable),
    'visible_marks': visible_marks(editable),
    'has_answer_items': items.filter(has_answer=True).count(),
    'reasons': dict(reasons.most_common()),
}
print(json.dumps(out, ensure_ascii=False, indent=1))
