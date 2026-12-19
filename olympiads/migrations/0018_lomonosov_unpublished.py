"""Ломоносов снят с раздела «Олимпиады» (решение владельца 16.12.2026).

Профиля экономики у олимпиады нет. В `data/olympiads/out/olympiads.jsonl` снятие
записано ещё 16.12, но базы-кандидаты v8–v10 сохранили `is_published=True`, и
пакет на бой вернул бы карточку (обход сайта 19.12.2026). Миграция снимает
публикацию в любой базе; данные олимпиады остаются. Обратная — возвращает.
"""
from django.db import migrations


def unpublish(apps, schema_editor):
    apps.get_model('olympiads', 'Olympiad').objects.filter(slug='lom').update(is_published=False)


def publish(apps, schema_editor):
    apps.get_model('olympiads', 'Olympiad').objects.filter(slug='lom').update(is_published=True)


class Migration(migrations.Migration):

    dependencies = [
        ('olympiads', '0017_variant_item_excluded_reason_500'),
    ]

    operations = [
        migrations.RunPython(unpublish, publish),
    ]
