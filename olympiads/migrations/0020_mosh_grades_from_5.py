"""МОШ по экономике: классы с 5-го, а не с 7-го (обход сайта 19.12.2026).

Карточка олимпиады писала «Классы 7–11», а вкладки отборочного начинались с
«5–6 классы»: задания для 5 и 6 класса МОШ публикует каждый сезон, с 2012/13
по 2025/26 (комплекты пакета). Справочник `data/olympiads/out/olympiads.jsonl`
исправлен тем же числом. Меняется только запись с прежним значением 7.
"""
from django.db import migrations


def forward(apps, schema_editor):
    Olympiad = apps.get_model('olympiads', 'Olympiad')
    Olympiad.objects.filter(slug='mosh', grade_min=7).update(grade_min=5)


def backward(apps, schema_editor):
    Olympiad = apps.get_model('olympiads', 'Olympiad')
    Olympiad.objects.filter(slug='mosh', grade_min=5).update(grade_min=7)


class Migration(migrations.Migration):

    dependencies = [
        ('olympiads', '0019_split_task_variants'),
    ]

    operations = [migrations.RunPython(forward, backward)]
