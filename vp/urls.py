"""Адреса тренажёра «Высшая проба, 1 тур».

⚠️ ПОРЯДОК ВАЖЕН: `a/…`, `r/…`, `wall/…`, `tg/…`, `variants/`, `my/`, `band/` и `format/`
объявлены ДО `<slug:slug>/…`.
Маршрут со слагом жаднее любого фиксированного слова, а вариант со слагом
«variants» или «my» тоже возможен – тогда он просто не откроется по своему
адресу, зато экраны раздела останутся на месте.

Вход требуется на `<слаг>/start/` и на `my/` (решение владельца 22.09.2026):
пройти вариант и посмотреть свой список попыток может только вошедший. Всё
остальное публично. Чужую попытку не откроет никто, кроме её владельца, — это
проверяет `views._get_attempt`.

Флаг `VP_SECTION_PUBLIC` (16.12.2026): экраны раздела обёрнуты в `gate` — при
выключенном разделе посетителю 404. НЕ обёрнуты намеренно: результат `r/…` (ссылки
людей), попытка `a/…` (начатую можно досдать) и вебхук бота `tg/hook/`.
"""
from django.urls import path

from vp import views, views_wall
from vp.visibility import section_gate as gate

app_name = 'vp'

urlpatterns = [
    path('', gate(views.index), name='index'),
    path('variants/', gate(views.variants), name='variants'),
    path('my/', gate(views.my_attempts), name='my'),
    path('band/', gate(views.remember_band), name='remember_band'),
    path('format/', gate(views.drill), name='drill'),
    path('format/check/', gate(views.format_check), name='format_check'),
    path('wall/email/<slug:slug>/', gate(views_wall.wall_email), name='wall_email'),
    path('wall/tg/<slug:slug>/', gate(views_wall.wall_tg), name='wall_tg'),
    path('wall/check/<slug:slug>/', gate(views_wall.wall_check), name='wall_check'),
    path('wall/state/', gate(views_wall.wall_state), name='wall_state'),
    path('wall/survey/<slug:slug>/', gate(views_wall.wall_survey), name='wall_survey'),
    path('tg/hook/', views_wall.tg_hook, name='tg_hook'),
    path('a/<str:code>/', views.take, name='take'),
    path('a/<str:code>/save/', views.save, name='save'),
    path('a/<str:code>/time/', views.time_left, name='time'),
    path('a/<str:code>/finish/', views.finish, name='finish'),
    path('a/<str:code>/practice-check/', views.practice_check, name='practice'),
    path('r/<str:code>/', views.result, name='result'),
    path('<slug:slug>/', gate(views.intro), name='intro'),
    path('<slug:slug>/start/', gate(views.start), name='start'),
]
