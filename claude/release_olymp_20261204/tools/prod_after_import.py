# Повтор миграций данных олимпиад после заливки пакета: при выкатке они отработали на пустых таблицах.
import importlib
from django.apps import apps
from django.db import transaction
from olympiads.models import OlympiadVariant as V, OlympiadVariantItem as I
from olympiads import tasks_import as ti
print('до', V.objects.count(), I.objects.count(), ti.catalog_counts())
with transaction.atomic():
    importlib.import_module('olympiads.migrations.0018_lomonosov_unpublished').unpublish(apps, None)
    for n in ('0019_split_task_variants', '0020_mosh_grades_from_5', '0021_mosh_tour_durations'):
        importlib.import_module('olympiads.migrations.' + n).forward(apps, None)
        print(n, V.objects.count(), I.objects.count())
print('после', V.objects.count(), I.objects.count(), ti.catalog_counts())
