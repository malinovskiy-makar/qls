"""Окно помощника `/assistant/` (макет А «Рабочий стол», холст 20.12.2026).

Слева история разговоров (сервер, `views_assistant_threads`), в центре
колонка переписки, справа полка с задачей, когда разговор к ней привязан.
Реплики идут тем же адресом, что и с главной (`api/assistant/turn/`), поэтому
лимиты, бюджет, тур и согласие на ИИ проверяет один и тот же сервис.

Доступ как у самого помощника: гость идёт на вход, выключенный флаг
`WECO_ASSISTANT` даёт 404 (выключен для всех — и гостю).
"""
import random
import uuid

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from .assistant import agent, context, files, memory, policy, quota, service, web

# Приветствия с холста (greetings.json). Имя подставляем, только если оно есть
# в профиле; модель его не видит: это строка страницы, а не запроса.
GREET_NAMED = ('С чего начнём, {n}?', 'Какую задачу разберём, {n}?',
               'Привет, {n}! Что решаем?', 'Что не сходится, {n}?')
GREET = ('Над чем думаем сегодня?', 'Снова за экономику? Поехали',
         'Какой шаг сегодня не даётся?', 'Разберём что-нибудь трудное?')

# Примеры пустого экрана: три группы по три вопроса.
EXAMPLES = (
    ('Решать', (
        'Подбери пять задач на сложение спроса с возрастающей сложностью',
        'Дай задачу на монополию с налогом, 10 класс',
        'Что порешать по эластичности перед регионом?',
    )),
    ('Разбираться', (
        'Почему при потолке цены возникает дефицит?',
        'Объясни модель Штакельберга на примере',
        'Как найти излишек потребителя по графику?',
    )),
    ('Готовиться к олимпиадам', (
        'Когда региональный этап ВсОШ по экономике?',
        'Что даёт диплом Высшей пробы при поступлении?',
        'Какие есть выездные школы по экономике?',
    )),
)


def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError):
        return ''


def assistant_window(request):
    # Помощник выключен для всех — окна нет ни для кого: гостя не зовём войти ради 404.
    if getattr(settings, 'WECO_ASSISTANT', 'off') not in ('staff', 'pilot'):
        raise Http404
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not policy.enabled(request.user):
        raise Http404
    name = (request.user.first_name or '').strip()[:40]
    pool = list(GREET) + ([g.format(n=name) for g in GREET_NAMED] if name else [])
    try:
        pk = int(request.GET.get('problem') or 0)
    except (TypeError, ValueError):
        pk = 0
    problem = context.visible(pk) if pk else None
    cfg = {
        'api': {
            'turn': reverse('catalog:assistant_turn'),
            'context': reverse('catalog:assistant_context'),
            'threads': reverse('catalog:assistant_threads'),
            'search': reverse('catalog:api_board_search'),
        },
        'who': request.user.pk,
        'thread': _uuid(request.GET.get('thread')),
        'problem': context.shelf(problem) if problem else None,
        'quota': quota.state(request.user),
    }
    if agent.enabled():
        cfg['api'].update(stream=reverse('catalog:assistant_stream'), stop=reverse('catalog:assistant_stop'),
                          rate=reverse('catalog:assistant_rate'))
        if files.enabled():
            cfg['api'].update(files=reverse('catalog:assistant_files'), link=reverse('catalog:assistant_photo_link'))
        if memory.enabled():
            cfg['api']['memory'] = reverse('catalog:assistant_memory')
        cfg['web'] = web.enabled(request.user)
        cfg['max'] = agent.MESSAGE_MAX
    return render(request, 'catalog/assistant_window.html', {
        'greeting': random.choice(pool),  # noqa: S311 — выбор фразы, не криптография
        'examples': EXAMPLES,
        'message_max': cfg.get('max', service.MESSAGE_MAX),
        'cfg': cfg,
    })
