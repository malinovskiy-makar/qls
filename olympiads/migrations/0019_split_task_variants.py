"""Комплект с несколькими вариантами одного задания делится на варианты.

Отборочный этап МОШ (и туры МОШ по финансовой грамотности) публикуется одним
PDF, где под каждым номером лежат все варианты: «№ 1, вариант 1», «вариант 2»,
«вариант 3». Пакет олимпиад залил такой PDF одним комплектом, и на сайте тур
выглядел как 30 заданий и 300 баллов, хотя участник решал 10 (решение
владельца 19.12.2026: варианты не склеиваются, ученик выбирает один).

Что делает:
- комплект `…-v1` с позициями `task_variant` = '1', '2', … остаётся
  вариантом 1: на нём позиции варианта 1;
- для варианта N создаётся комплект `…-vN` с подписью `vN` — так пакет уже
  называет варианты МОШ 2017/18, и навигатор показывает их «Вариант N»;
  классы и PDF копируются, позиции варианта N переезжают на новый комплект;
- счётчики комплектов пересчитываются по их позициям.

Не трогает: комплекты, где есть рабочая позиция без варианта, где `task_variant` не число (пункты «а», «б»
у ВП Фингра) и где ключ `…-vN` уже занят. Задачи банка, ответы, решения и
попытки не меняются (позиция просто меняет комплект; служебное задание
тренировки берёт задачи из позиций).

Обратно: позиции новых комплектов возвращаются на `…-v1`, новые комплекты
удаляются. Новый комплект узнаётся по позициям: у всех `task_variant` = N
(у вариантов пакета 2017/18 он пуст).
"""
import re

from django.db import migrations

SUFFIX = re.compile(r'^(?P<base>.+)-v1$')
COPY_SKIP = {'id', 'kit_key', 'variant_label'}


def _recount(variant, Item):
    items = list(Item.objects.filter(variant=variant))
    variant.tasks_total = len(items)
    variant.tasks_clean = sum(1 for i in items if i.quality == 'clean')
    variant.tasks_flagged = len(items) - variant.tasks_clean
    variant.tasks_with_answer = sum(1 for i in items if i.has_answer)
    variant.tasks_with_solution = sum(1 for i in items if i.has_solution)
    variant.tasks_with_criteria = sum(1 for i in items if i.has_criteria)
    variant.problem_count = variant.tasks_total
    variant.has_solutions = variant.tasks_with_solution > 0
    variant.save(update_fields=[
        'tasks_total', 'tasks_clean', 'tasks_flagged', 'tasks_with_answer',
        'tasks_with_solution', 'tasks_with_criteria', 'problem_count',
        'has_solutions'])


def plan(Variant, Item):
    """[(комплект, {номер варианта: [позиции]})] — что делить."""
    out = []
    candidates = (Variant.objects.filter(items__task_variant__regex=r'^[0-9]+$')
                  .distinct().order_by('pk'))
    for variant in candidates:
        match = SUFFIX.match(variant.kit_key or '')
        if not match or variant.variant_label != 'v1':
            continue
        groups, loose_live = {}, False
        for item in Item.objects.filter(variant=variant):
            tv = (item.task_variant or '').strip()
            if not tv:
                loose_live |= not item.excluded
                continue
            if not tv.isdigit():
                groups = None
                break
            groups.setdefault(int(tv), []).append(item)
        if not groups or loose_live or len(groups) < 2 or 1 not in groups:
            continue
        # Набор номеров у вариантов обычно одинаковый. У четырёх комплектов
        # пакета в одном варианте не хватает заданий (дефект пакета): такой
        # вариант всё равно отделяется и показывает честно, сколько есть.
        keys = ['{}-v{}'.format(match['base'], n) for n in groups if n != 1]
        if Variant.objects.filter(kit_key__in=keys).exists():
            continue
        out.append((variant, groups))
    return out


def forward(apps, schema_editor):
    Variant = apps.get_model('olympiads', 'OlympiadVariant')
    Item = apps.get_model('olympiads', 'OlympiadVariantItem')
    Grade = apps.get_model('olympiads', 'OlympiadVariantGrade')
    File = apps.get_model('olympiads', 'OlympiadVariantFile')
    fields = [f.name for f in Variant._meta.concrete_fields
              if f.name not in COPY_SKIP]
    for variant, groups in plan(Variant, Item):
        base = SUFFIX.match(variant.kit_key)['base']
        grades = list(Grade.objects.filter(variant=variant))
        files = list(File.objects.filter(variant=variant))
        for number, items in sorted(groups.items()):
            if number == 1:
                continue
            twin = Variant(**{f: getattr(variant, f) for f in fields})
            twin.kit_key = '{}-v{}'.format(base, number)
            twin.variant_label = 'v{}'.format(number)
            twin.save()
            Grade.objects.bulk_create(
                [Grade(variant=twin, grade=g.grade) for g in grades])
            for f in files:
                f.pk = None
                f.variant = twin
                f.save()
            files = list(File.objects.filter(variant=variant))
            Item.objects.filter(pk__in=[i.pk for i in items]).update(variant=twin)
            _recount(twin, Item)
        _recount(variant, Item)


def backward(apps, schema_editor):
    Variant = apps.get_model('olympiads', 'OlympiadVariant')
    Item = apps.get_model('olympiads', 'OlympiadVariantItem')
    Attempt = apps.get_model('olympiads', 'TrainingAttempt')
    for twin in Variant.objects.filter(kit_key__regex=r'-v[0-9]+$').order_by('pk'):
        head, _, n = twin.kit_key.rpartition('-v')
        if n == '1':
            continue
        values = set(Item.objects.filter(variant=twin)
                     .values_list('task_variant', flat=True))
        if values != {n}:
            continue
        variant = Variant.objects.filter(kit_key=head + '-v1').first()
        if variant is None:
            continue
        Item.objects.filter(variant=twin).update(variant=variant)
        # Попытки варианта N не теряются: переезжают на склеенный комплект.
        Attempt.objects.filter(variant=twin).update(variant=variant)
        twin.delete()
        _recount(variant, Item)


class Migration(migrations.Migration):

    dependencies = [
        ('olympiads', '0018_lomonosov_unpublished'),
    ]

    operations = [migrations.RunPython(forward, backward)]
