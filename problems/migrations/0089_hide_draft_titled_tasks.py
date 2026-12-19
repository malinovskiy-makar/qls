"""Убрать из каталога задачи с черновыми названиями (решение владельца 19.12.2026).

Обход сайта 19.12 нашёл их в первом ряду каталога: «Задачка для теста»,
«Простой тестик по КПВ (бета? гамма?)» и соседи из того же набора МатЭк
(08.06.2026). Задачи скрываются руками (`status='hidden'`): тексты, ответы и
решения не трогаются (ADR 0005), вердикт ревью остаётся. Совпадение — по номеру
И точному названию, поэтому в базе, где у номера другое название, ничего не
меняется. Обратная операция возвращает `published` ровно тем, кого скрыла эта.
"""
from django.db import migrations

TASKS = {
    30019: 'Искушенный кондитер (бета/гамма/эпсилон)',
    30020: 'Простой тестик по КПВ (бета? гамма?)',
    30021: 'Шпионим за шпионом (бета/гамма/эпсилон)',
    30022: 'Задачка для теста',
    30023: 'Задачка для теста. Гамма. Математика',
    30024: 'Девочки, не ссорьтесь! (гамма/эпсилон)',
    30027: 'Полный ответ, тигры, эпсилон',
}


def _matching(Problem, status):
    ids = [pk for pk, title in Problem.objects.filter(pk__in=TASKS, status=status)
           .values_list('pk', 'title') if TASKS[pk] == title]
    return Problem.objects.filter(pk__in=ids)


def hide(apps, schema_editor):
    Problem = apps.get_model('problems', 'Problem')
    _matching(Problem, 'published').update(status='hidden')


def unhide(apps, schema_editor):
    Problem = apps.get_model('problems', 'Problem')
    _matching(Problem, 'hidden').update(status='published')


class Migration(migrations.Migration):

    dependencies = [
        ('problems', '0088_userprofile_db_defaults'),
    ]

    operations = [
        migrations.RunPython(hide, unhide),
    ]
