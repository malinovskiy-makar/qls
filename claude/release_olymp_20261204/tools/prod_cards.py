# Карточки четырёх профилей: справочник их не заводит, а пакет без них не ляжет.
# Названия и разделы — olympiads/kits_import.py и claude/olymp_v2_20261219/tools/dev_seed.py, классы — по комплектам пакета.
import json
from django.db import transaction
from olympiads.kits_import import HSE, MOSH_ORG
from olympiads.models import Olympiad
G = {}
for line in open('/pkg/variants.jsonl', encoding='utf-8'):
    v = json.loads(line); G.setdefault(v['olympiad'], set()).update(v['grades'])
rows = (
    ('vp-fingram', 'Высшая проба по финансовой грамотности', 'ВП: финграмотность', HSE, 'https://olymp.hse.ru/mmo/'),
    ('vp-ob', 'Высшая проба по основам бизнеса', 'ВП: основы бизнеса', HSE, 'https://olymp.hse.ru/mmo/'),
    ('mosh-fingram', 'Московская олимпиада школьников по финансовой грамотности', 'МОШ: финграмотность', MOSH_ORG, ''),
    ('mosh-entrepreneurship', 'Московская олимпиада школьников по предпринимательству', 'МОШ: предпринимательство', MOSH_ORG, ''),
)
with transaction.atomic():
    for slug, full, short, org, url in rows:
        g = sorted(G[slug])
        o, new = Olympiad.objects.get_or_create(slug=slug, defaults=dict(
            name_full=full, name_short=short, organizer=org, official_url=url, kind=Olympiad.Kind.PERECHEN,
            grade_min=g[0], grade_max=g[-1], display_group='related', is_published=True, is_placeholder=False))
        print(slug, 'создана' if new else 'уже есть', o.grade_min, o.grade_max)
