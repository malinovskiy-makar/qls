"""Д8: таблица «категория → было → починено → снято сверкой / устарело → осталось».

    ./venv313/bin/python claude/finish_olymp_20261031/tools/d8_table.py

Было — `reports/phase-1_stats.json` (позиции, без исключённых). Починено /
снято — сумма снятых причин по ЗАПИСАННЫМ отчётам сессии (applied = true):
«сверено с PDF» — правило verify, «устарело» — правило stale и снятие
собственных причин командами Д6/Д7, «починено» — остальные правила.
Осталось — `reports/d8_stats.json` (свежий tools/stats.py).
"""
import collections
import glob
import gzip
import json
import os

R = 'claude/finish_olymp_20261031/reports'
before = json.load(open(os.path.join(R, 'phase-1_stats.json')))['reasons']
after = json.load(open(os.path.join(R, 'd8_stats.json')))['reasons']
moved = collections.defaultdict(collections.Counter)


def load(path):
    opener = gzip.open if path.endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8') as fh:
        return json.load(fh)


for path in sorted(glob.glob(os.path.join(R, 'olympiads_*.json*'))):
    data = load(path)
    if not data.get('applied'):
        continue
    name = os.path.basename(path)
    kind = ('сверено с PDF' if 'review_verify' in name else
            'устарело' if 'review_stale' in name else 'починено')
    for key in ('item_edits', 'item_unflags'):
        for e in data.get(key) or []:
            old, new = e['reasons']
            for r in old:
                if r not in new:
                    k = kind if key == 'item_edits' or 'inline' in name else 'устарело'
                    moved[r][k if not ('split_parts' in name and r.startswith('пункты в')) else 'починено'] += 1
rows = sorted(set(before) | set(after), key=lambda r: -before.get(r, 0))
print('| причина | было | починено | сверено с PDF | устарело | осталось |')
print('|---|---|---|---|---|---|')
for r in rows:
    m = moved[r]
    print('| {} | {} | {} | {} | {} | {} |'.format(r, before.get(r, 0), m['починено'], m['сверено с PDF'],
                                                m['устарело'], after.get(r, 0)))
print('| **всего позиций «под вопросом»** | 3 525 | | | | {} |'.format(
    json.load(open(os.path.join(R, 'd8_stats.json')))['items_flagged_all_incl_excluded']))
