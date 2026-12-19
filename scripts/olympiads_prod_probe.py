"""Зонд боевой базы перед переносом олимпиад, версия 3 (16.12.2026). ТОЛЬКО ЧИТАЕТ.

Файл самодостаточный: в клоне на сервере (боевая ветка) его нет. Положить на
сервер в /tmp/prod_probe.py и запустить из /srv/weconomics/app/deploy:

    docker compose exec -T web python manage.py shell -v 0 < /tmp/prod_probe.py > /tmp/olymp_probe.json

Файл /tmp/olymp_probe.json целиком отдать Claude.

Что выясняет:
- свободны ли на бою номера (id), под которыми на площадке лежат новые
  данные олимпиад: задачи 53 709–61 968, пункты от 86 498, ссылки на
  источник от 53 702; сколько рисунков задач уже есть;
- какие олимпиады, этапы, комплекты и источники фактов уже есть на бою;
- есть ли на бою темы, метки и источники, на которые ссылаются новые задачи;
- отпечатки 462 задач банка, на которые ссылаются позиции комплектов;
- какие миграции olympiads применены.

Ни одной записи в базу: только чтение. Модели — только те, что есть в боевой
ветке (позиций и файлов комплектов там ещё нет).
"""
import hashlib
import json

from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from django.db.models import Count

from olympiads import models as om
from problems.models import Problem, ProblemFigure, ProblemPart, Source, SourceReference, Tag, Topic

LINKED = [int(x) for x in """
11 15 59 76 84 90 111 135 136 175 191 229 266 269 343 356 364 380 402 442 469 518 577 578 597
638 642 650 673 677 682 690 694 697 721 730 746 752 760 770 784 794 808 810 813 820 872 883 886
891 901 928 940 957 958 963 978 984 1014 1022 1040 1081 1084 1088 1096 1126 1149 1156 1186 1191
1210 1213 1244 1246 1260 1285 1313 1355 1379 1395 1402 1438 1445 1450 1482 1501 1520 1530 1553
1556 1563 1580 1589 1606 1614 1620 1626 1633 1643 1653 1659 1662 1685 1688 1723 1726 1739 1752
1757 1773 1786 1790 1812 1834 1849 1877 1907 1958 1973 1989 2024 2026 2091 2116 2124 2141 2154
2155 2156 2181 2188 2201 2217 2250 2274 2313 2314 2331 2353 2410 2421 2436 2447 2456 2466 2503
2504 2505 2551 2571 2618 2788 2862 2867 3066 3074 3075 3106 3220 3659 4109 4225 4486 4827 5476
5477 5478 5495 5511 5512 5515 5516 5518 5528 5532 5553 5582 5583 5591 5615 5661 5673 5674 5716
5725 5772 5785 5791 5850 5876 5905 5907 5908 5910 5918 5930 5942 5995 5996 6070 6097 6112 6128
6132 6133 6134 6139 6141 6142 6143 6154 6159 6185 6245 6255 6260 6262 6264 6267 6272 6275 6365
6381 6414 6427 6434 6436 6445 6453 6454 6472 6544 6545 6575 6582 6583 6588 6600 6601 6608 6619
6623 6641 6644 6649 6654 6655 6663 6666 6667 6673 6678 6680 6681 6684 6685 6713 6749 6755 6772
6773 6775 6780 6784 6789 6791 6798 6833 6842 6889 6906 6931 6932 6935 6963 6968 6981 7000 7014
7028 7090 7093 7148 7149 7151 7156 7163 7167 7169 7226 7244 7245 7275 7301 7309 7310 7311 7319
7357 7358 7359 7362 7363 7364 7365 7366 7367 7380 7381 7404 7418 7419 7463 26384 26395 26418
26419 26421 26569 26616 27417 27476 27694 27808 27860 28039 28220 28256 28838 29100 29286 29498
30060 31116 31346 32584 32872 33336 33406 33681 33682 33687 33688 33692 33693 33731 33778 34678
35018 35119 35570 36131 36319 36468 36841 36870 37212 38191 38377 38734 39034 40347 40414 40980
41410 41474 41647 41668 42663 43066 43242 43245 49670 49847 49904 50419 50848 51106 51336 51376
51421 51541 51542 51745 52155 52161 52164 52169 52413 52461 52462 52491 52981 52988 53181 53494
53495 53496 53497 53501 53508 53509 53510 53511 53514 53525 53526 53527 53528 53529 53534 53543
53545 53546 53549 53550 53552 53556 53560 53565 53566 53572 53577 53578 53579 53580 53582 53592
53593 53600 53601 53604 53608 53612 53614 53615 53616 53623 53627 53628 53630 53635 53642 53643
53644 53645 53652 53653 53655 53659 53665 53666 53667 53668 53673 53674 53679 53685 53687 53691
53703 53704
""".split()]
TOPICS = [847, 806, 68, 101, 145, 841, 11, 842, 1, 691, 99, 3, 20, 330, 316, 843, 32, 75, 849, 416, 111, 56, 112, 845, 29, 100, 383, 107, 711, 110, 113, 117, 102, 88, 94, 57, 96, 214, 95, 98, 34, 116, 114, 229, 371, 106, 844, 610, 619, 108, 846, 609, 18, 97, 27, 370, 22, 105, 615]
TAGS = [4, 6, 8, 11, 62, 22, 480, 10, 425, 433, 532, 361, 382, 14, 24, 49, 459, 503, 535, 9, 50, 51,
        102, 33, 110, 30, 59, 15, 16, 47, 74, 27, 23, 31, 153, 48, 52, 25, 84, 42, 17, 139, 7,
        12, 18, 396, 550, 362, 498, 327, 93, 123, 397, 421, 353, 378, 419, 405, 530, 381, 533,
        32, 164, 126, 482, 35, 346, 521, 26, 380, 513, 415, 453, 551, 273, 21, 552, 383, 481,
        78, 390, 29, 436, 117, 280, 63, 324, 386, 467, 490, 404, 548, 388, 443, 43, 41, 39, 408,
        448, 455, 356, 374, 458, 40, 392, 483, 531, 474, 350, 442, 520, 427, 429, 491, 499, 369,
        450, 410, 506, 385, 447, 511, 514, 435, 494, 406, 359, 416, 497, 542, 423, 472, 444,
        462, 393, 432, 515, 471, 485, 439, 348, 355, 538, 466, 367, 354, 464, 430, 412, 401]
SOURCES = [26, 2, 25, 27, 28]


def fingerprint(p):
    text = '\x1f'.join([p.statement or '', p.answer or '', p.solution or ''])
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def span(model, lo, hi=None):
    qs = model.objects.filter(id__gte=lo)
    if hi is not None:
        qs = qs.filter(id__lte=hi)
    return qs.count()


def top(model):
    return model.objects.order_by('-id').values_list('id', flat=True).first()


found = {p.id: fingerprint(p) for p in Problem.objects.filter(id__in=LINKED).only(
    'id', 'statement', 'answer', 'solution')}
out = {
    'version': 3,
    'vendor': connection.vendor,
    'ids': {
        'problem': {'count': Problem.objects.count(), 'max': top(Problem),
                    'taken_53709_61968': span(Problem, 53709, 61968),
                    'taken_above_53708': span(Problem, 53709)},
        'part': {'count': ProblemPart.objects.count(), 'max': top(ProblemPart),
                 'taken_from_86498': span(ProblemPart, 86498)},
        'figure': {'count': ProblemFigure.objects.count(), 'max': top(ProblemFigure)},
        'sourceref': {'count': SourceReference.objects.count(), 'max': top(SourceReference),
                      'taken_from_53702': span(SourceReference, 53702)},
    },
    'migrations_olympiads': sorted(MigrationRecorder.Migration.objects.filter(
        app='olympiads').values_list('name', flat=True)),
    # Поля — только те, что есть в боевой схеме (is_placeholder мог не доехать).
    'olympiads': list(om.Olympiad.objects.order_by('id').values_list(*[
        f for f in ('id', 'slug', 'is_published', 'is_placeholder')
        if f in {x.name for x in om.Olympiad._meta.fields}])),
    'stages': list(om.OlympiadStage.objects.order_by('id').values_list(
        'id', 'olympiad__slug', 'code', 'name')),
    'variants': list(om.OlympiadVariant.objects.order_by('id').values_list(
        'id', 'olympiad__slug', 'stage_id', 'year', 'grade', 'variant_label', 'is_placeholder')),
    'factsources': list(om.FactSource.objects.order_by('id').values_list('id', 'url')),
    'training_attempts': om.TrainingAttempt.objects.count(),
    'topics': list(Topic.objects.filter(id__in=TOPICS).values_list('id', 'name')),
    'tags': list(Tag.objects.filter(id__in=TAGS).values_list('id', 'name')),
    'sources': list(Source.objects.filter(id__in=SOURCES).values_list('id', 'name')),
    # v3 (16.12): перенос сопоставляет источники задач по имени — нужен весь список.
    'sources_all': list(Source.objects.order_by('id').values_list('id', 'name', 'year')),
    # v3: рисунки у связанных задач банка — пакет их не переносит.
    'linked_figures': {str(k): v for k, v in ProblemFigure.objects.filter(
        problem_id__in=LINKED).values_list('problem_id').annotate(n=Count('id'))},
    'linked': {'asked': len(LINKED), 'found': len(found),
               'fingerprints': {str(k): v for k, v in sorted(found.items())}},
}
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
