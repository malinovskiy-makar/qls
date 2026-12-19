"""МОШ: время тура у комплектов, где его не было (поиск источников 19.12.2026).

Без времени комплект предлагал только «Без времени». Числа взяты из новостей
mos.olimpiada.ru и регламентов mosecon.olimpiada.ru (адреса — в таблице ниже).
Пишется ТОЛЬКО в пустое `duration_minutes`; заданное раньше не трогаем
(у МОШ 2017/18 пакет уже дал 90 и 75 минут). Сезоны, для которых источник
времени не назвал или назвал «24 часа» (это не тур на время), остаются пустыми.
Обратный ход снимает ровно записанное этой миграцией: в таблице только
сезоны, где до неё времени не было ни у одного комплекта.
"""
from django.db import migrations

# (олимпиада, этап, сезон) -> минуты или [(наименьший класс комплекта до, минуты), ...]
DURATIONS = {
    # Экономика, отборочный (дистанционный) этап, одно время на все классы.
    ('mosh', 'qual', '2018/19'): 90,    # mos.olimpiada.ru/news/1548 «1,5 часа»
    ('mosh', 'qual', '2019/20'): 120,   # /news/1907 «два часа»
    ('mosh', 'qual', '2020/21'): 150,   # /news/2250 «150 минутами»
    ('mosh', 'qual', '2021/22'): 180,   # mosecon Регламент_2022.pdf, п. 2.2
    # 2022/23 и 2023/24 (180 минут) пакет уже заполнил — их здесь нет, чтобы
    # обратный ход не стёр чужие значения.
    ('mosh', 'qual', '2024/25'): 180,   # /news/3817; Регламент_2025.pdf, п. 2.4
    ('mosh', 'qual', '2025/26'): 180,   # Регламент_2026.pdf, п. 2.4
    # Финансовая грамотность (олимпиада fingram), туры на время.
    ('mosh-fingram', 'qual', '2020/21'): 240,                       # /news/2330 «4 часа»
    ('mosh-fingram', 'qual', '2023/24'): [(6, 90), (8, 120), (11, 150)],   # /news/3295
    ('mosh-fingram', 'qual', '2024/25'): [(6, 90), (8, 120), (11, 150)],   # /news/3780
    ('mosh-fingram', 'final', '2017/18'): [(7, 180), (11, 210)],    # /news/1201
    ('mosh-fingram', 'final', '2018/19'): [(7, 150), (11, 180)],    # /news/1512, расписание
    ('mosh-fingram', 'final', '2019/20'): 180,                      # /news/1864
    ('mosh-fingram', 'final', '2020/21'): 180,                      # /news/2405
    ('mosh-fingram', 'final', '2021/22'): 235,                      # /news/2685, 10:15–14:10
    ('mosh-fingram', 'final', '2022/23'): 235,                      # /news/3050
    ('mosh-fingram', 'final', '2023/24'): [(6, 90), (8, 120), (11, 150)],  # /news/3556
    ('mosh-fingram', 'final', '2024/25'): 180,                      # /news/4014
    ('mosh-fingram', 'final', '2025/26'): 180,                      # /news/4483
}


def _minutes(rule, low):
    if isinstance(rule, int):
        return rule
    if low is None:
        return None
    for upto, minutes in rule:
        if low <= upto:
            return minutes
    return None


def _kits(apps):
    Variant = apps.get_model('olympiads', 'OlympiadVariant')
    Grade = apps.get_model('olympiads', 'OlympiadVariantGrade')
    for (slug, stage, season), rule in DURATIONS.items():
        qs = Variant.objects.filter(olympiad__slug=slug, stage__code=stage, season=season)
        for v in qs:
            grades = list(Grade.objects.filter(variant_id=v.pk).values_list('grade', flat=True))
            yield v, _minutes(rule, min(grades) if grades else None)


def forward(apps, schema_editor):
    for v, minutes in _kits(apps):
        if minutes and v.duration_minutes is None:
            v.duration_minutes = minutes
            v.save(update_fields=['duration_minutes'])


def backward(apps, schema_editor):
    for v, minutes in _kits(apps):
        if minutes and v.duration_minutes == minutes:
            v.duration_minutes = None
            v.save(update_fields=['duration_minutes'])


class Migration(migrations.Migration):

    dependencies = [
        ('olympiads', '0020_mosh_grades_from_5'),
    ]

    operations = [migrations.RunPython(forward, backward)]
