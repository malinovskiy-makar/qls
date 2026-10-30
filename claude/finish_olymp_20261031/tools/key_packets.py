"""Д8: пакеты для разбора таблиц ответов — по одному на комплект с тестами без ключа.

    ./venv313/bin/python manage.py shell --settings=config.settings_olympiads_screens \
        < claude/finish_olymp_20261031/tools/key_packets.py

Пишет claude/finish_olymp_20261031/tmp/keys/packet_<комплект>.json: задания
(ключ пакета, номер, метки и тексты вариантов, начало условия) и текст PDF
решений/ответов комплекта (pdftotext -layout). Только читает базу.
"""
import collections
import json
import os

from olympiads import pdf_text
from olympiads.management.commands.dedupe_problem_parts import load_parts
from olympiads.models import OlympiadVariantItem as Item

NO_KEY = ('тест без ключа', 'очередь ВсОШ: тест без ключа')
OUT = 'claude/finish_olymp_20261031/tmp/keys'
items = [i for i in Item.objects.filter(quality='flagged').select_related('variant__olympiad', 'problem')
         if any(r in NO_KEY for r in i.quality_reasons)]
by = collections.defaultdict(list)
for i in items:
    by[i.variant_id].append(i)
parts = load_parts({i.problem_id for i in items})
made = skipped = 0
for vid, its in sorted(by.items()):
    v = its[0].variant
    files = pdf_text.kind_files(v, 'решени', 'ответ', 'ключ')
    if not files:
        skipped += len(its)
        continue
    packet = {'variant': vid, 'olympiad': v.olympiad.slug, 'kit': v.kit_key,
              'answer_pdfs': [{'file': os.path.basename(f), 'text': pdf_text.text(f)} for f in files],
              'tasks': [{'ref_key': i.ref_key, 'number': i.number, 'problem': i.problem_id,
                         'statement_start': (i.problem.statement or '')[:300],
                         'options': [[p['label'], p['statement'][:80]] for p in parts.get(i.problem_id, [])]}
                        for i in sorted(its, key=lambda x: x.order)]}
    with open(os.path.join(OUT, 'packet_{}.json'.format(vid)), 'w', encoding='utf-8') as fh:
        json.dump(packet, fh, ensure_ascii=False, indent=1)
    made += 1
print('пакетов', made, 'заданий без файла ответов', skipped)
