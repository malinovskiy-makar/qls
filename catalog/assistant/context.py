"""Привязка разговора к задаче: короткоживущий подписанный указатель и версия.

Клиент не присылает номер задачи как право. Он присылает `context_token`,
который выдал сервер: внутри — владелец, задача и версия показанного
условия. Задачу сняли с каталога или поменяли текст — ветка честно
говорит «условие изменилось», а не отвечает по старому.
"""
import hashlib

from django.core import signing

SALT = 'weco-assistant-context'
MAX_AGE = 6 * 3600


CHANGED_TEXT = ('Условие задачи изменилось после того, как ты её открыл. '
                'Обнови карточку, чтобы мы говорили об одном тексте.')


class ContextError(Exception):
    """Человеческий текст отказа привязки (снято, чужое, устарело)."""


def revision(problem):
    """Версия показанного ученику: условие и подпункты."""
    parts = '\n'.join('%s|%s' % (p.label or '', p.statement or '')
                      for p in problem.parts.all().order_by('pk'))
    raw = '%s\n%s' % (problem.statement or '', parts)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]


def issue(user, problem):
    rev = revision(problem)
    token = signing.dumps({'u': user.pk, 'p': problem.pk, 'r': rev}, salt=SALT, compress=True)
    return {'context_token': token, 'problem_id': problem.pk, 'bound_revision': rev}


def source_of(problem):
    """Откуда задача, одной строкой: «МОШ, заключительный, 2024, 10 класс». Нет источника — ''."""
    ref = problem.source_references.select_related('source').first()
    if ref is None:
        return ''
    return ', '.join(str(x) for x in (ref.source.name, ref.stage, ref.year,
                                      ref.grade and '%s класс' % ref.grade) if x)[:120]


def shelf(problem):
    """Задача для полки окна: то, что и так видно в каталоге, без ответа и решения."""
    from django.urls import reverse

    from catalog import calc2_link

    from . import finder

    topics = list(problem.topics.all())
    more = [{'label': 'Графики: ' + x['name'], 'href': x['url']}
            for x in calc2_link.links_for(problem.pk, list(problem.tags.all()), topics)[:2]]
    if topics:
        more.append({'label': 'Ещё задачи по теме',
                     'href': '%s?topic=%d' % (reverse('catalog:problem_list'), topics[0].pk)})
    return {'id': problem.pk, 'title': finder.title(problem), 'source': source_of(problem),
            'topic': topics[0].name if topics else '', 'difficulty': problem.difficulty,
            'intro': (problem.statement or '').strip()[:4000],
            'url': reverse('catalog:problem_detail', args=[problem.pk]), 'more': more}


def visible(pk):
    """Задача видна в каталоге сейчас (тот же шлюз, что у страницы задачи)."""
    from catalog.filters import base_queryset

    return base_queryset('catalog').filter(pk=pk).first()


def resolve(user, token, expected_revision=''):
    """Указатель → задача. Чужой, просроченный, снятый или изменённый — ContextError."""
    try:
        data = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.SignatureExpired:
        raise ContextError('Карточка открыта давно: обнови страницу задачи.')
    except signing.BadSignature:
        raise ContextError('Не узнаю эту задачу: открой её заново.')
    if data.get('u') != user.pk:
        raise ContextError('Не узнаю эту задачу: открой её заново.')
    problem = visible(data.get('p'))
    if problem is None:
        raise ContextError('Этой задачи сейчас нет в каталоге. Могу подобрать похожую.')
    current = revision(problem)
    if current != data.get('r') or (expected_revision and expected_revision != current):
        raise ContextError(CHANGED_TEXT)
    return problem, current
