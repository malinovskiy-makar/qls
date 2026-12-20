"""Д8/Д9: сколько основных туров решаемы (ни одной позиции «под вопросом») и что их держит.

    ./venv313/bin/python manage.py shell --settings=config.settings_olympiads_screens \
        < claude/finish_olymp_20261031/tools/tour_block.py
"""
import collections
import json

from olympiads import navigator as nav
from olympiads.models import OlympiadVariantItem as I

base = list(nav.base_variants())
by = collections.defaultdict(list)
for i in I.objects.filter(variant_id__in=[v.pk for v in base], excluded=False):
    by[i.variant_id].append(i)
per_olymp = collections.defaultdict(lambda: [0, 0])
dist = collections.Counter()
blockers = collections.Counter()
single = collections.Counter()
for v in base:
    its = by.get(v.pk, [])
    if not its:
        continue
    flagged = [i for i in its if i.quality == 'flagged']
    per_olymp[v.olympiad.slug][0 if not flagged else 1] += 1
    dist[min(len(flagged), 5)] += 1
    reasons = collections.Counter(r for i in flagged for r in set(i.quality_reasons))
    for r in reasons:
        blockers[r] += 1
    if len(flagged) == 1:
        for r in flagged[0].quality_reasons:
            single[r] += 1
print(json.dumps({'solvable_vs_pdf': dict(per_olymp), 'flagged_per_tour': sorted(dist.items()),
                  'tours_blocked_by': blockers.most_common(25),
                  'one_flag_tours_reasons': single.most_common(20)}, ensure_ascii=False, indent=1))
