"""История разговоров единого помощника и остаток лимитов (20.12.2026).

Список, чтение, переименование, закрепление и удаление своих разговоров.
Доступ как у самого помощника (`views_assistant._gate`): гость 403, флаг не
пускает 404. Чужой разговор 404: по номеру нельзя узнать, что он есть.
"""
import uuid

from django.db.models import Count, IntegerField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from .assistant import context, files, memory, quota, service
from .views_assistant import _body, _gate

LIST_MAX = 100
TURNS_MAX = 60
TITLE_MAX = 120
SEARCH_MAX = 200


def _alive(user):
    from problems.models_platform import AssistantThread

    return AssistantThread.objects.filter(user=user, deleted_at__isnull=True)


def _visible_titles(ids):
    """Названия задач, которые видны в каталоге сейчас: скрытая задача без названия."""
    from catalog.filters import base_queryset

    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(base_queryset('catalog').filter(pk__in=ids).values_list('pk', 'title'))


def _card(t, titles, turns=None):
    out = {'id': str(t.thread), 'title': t.title, 'pinned': t.pinned,
           'created_at': t.created_at.isoformat(), 'updated_at': t.updated_at.isoformat(),
           'problem_id': t.problem_id, 'problem_title': titles.get(t.problem_id, ''),
           'surface': t.surface, 'kind': t.kind}
    if turns is not None:
        out['turns'] = turns
    return out


@require_GET
def api_threads(request):
    """Свои разговоры: закреплённые сверху, затем по сортировке; поиск по заголовку и репликам."""
    from problems.models_platform import ChatTurn

    stop = _gate(request)
    if stop:
        return stop
    user = request.user
    rows = _alive(user)
    q = ' '.join(str(request.GET.get('q') or '').split())[:SEARCH_MAX]
    if q:
        said = ChatTurn.objects.filter(user=user, user_text__icontains=q,
                                       thread__isnull=False).values('thread')
        rows = rows.filter(Q(title__icontains=q) | Q(thread__in=said))
    n = (ChatTurn.objects.filter(user=user, thread=OuterRef('thread')).order_by()
         .values('thread').annotate(c=Count('pk')).values('c'))
    rows = rows.annotate(n=Coalesce(Subquery(n, output_field=IntegerField()), 0))
    order = '-created_at' if request.GET.get('sort') == 'created' else '-updated_at'
    rows = list(rows.order_by('-pinned', order, '-pk')[:LIST_MAX])
    titles = _visible_titles(t.problem_id for t in rows)
    return JsonResponse({'threads': [_card(t, titles, t.n) for t in rows],
                         'quota': quota.state(user)})


def _alive_files(row):
    """Страницы реплики в порядке отправки; удалённых учеником здесь уже нет."""
    alive = {f.pk: f for f in row.attachments.all()}
    return [files.card(alive[f['id']]) for f in (row.envelope or {}).get('files') or [] if f['id'] in alive]


def _turn(row):
    return {'id': row.pk, 'turn_uuid': str(row.client_uuid) if row.client_uuid else None,
            'text': row.user_text, 'quote': row.quote, 'reply': row.reply,
            'envelope': service._envelope(row), 'mode': row.effective_mode or row.mode,
            'files': _alive_files(row), 'rating': row.rating, 'rating_text': row.rating_text,
            'created_at': row.created_at.isoformat(), 'failed': bool(row.error)}


@require_http_methods(['GET', 'POST'])
def api_thread(request, thread_id):
    """GET — реплики разговора; POST — rename, pin, unpin, delete."""
    from problems.models_platform import ChatTurn

    stop = _gate(request)
    if stop:
        return stop
    try:
        key = uuid.UUID(str(thread_id))
    except ValueError:
        raise Http404
    t = _alive(request.user).filter(thread=key).first()
    if t is None:
        raise Http404
    if request.method == 'POST':
        return _act(request, t)
    rows = list(ChatTurn.objects.filter(user=request.user, thread=key, replaced=False)
                .prefetch_related('attachments').order_by('-created_at', '-pk')[:TURNS_MAX])
    rows.reverse()
    titles = _visible_titles([t.problem_id])
    out = _card(t, titles)
    problem = context.visible(t.problem_id) if t.problem_id in titles else None
    out['context_token'] = context.issue(request.user, problem)['context_token'] if problem else None
    out['task'] = context.shelf(problem) if problem else None
    out['turns'] = [_turn(r) for r in rows]
    seen = {f['id']: f for t in out['turns'] for f in t['files']}
    out['files'] = list(seen.values())
    out['unsent'] = [files.card(f) for f in files.unsent(request.user, key)] if files.enabled() else []
    return JsonResponse(out)


def _act(request, t):
    data = _body(request)
    action = data.get('action')
    if action == 'rename':
        title = ' '.join(str(data.get('title') or '').split())[:TITLE_MAX]
        if not title:
            return JsonResponse({'error': 'Напиши название разговора.'}, status=400)
        t.title, t.title_auto = title, False
        t.save(update_fields=['title', 'title_auto'])
    elif action in ('pin', 'unpin'):
        t.pinned = action == 'pin'
        t.save(update_fields=['pinned'])
    elif action == 'delete':
        # Мягкое удаление: разговор пропадает из списка и чтения. Текст реплик пока
        # остаётся в журнале беты (ChatTurn); стирает его отзыв согласия на помощника
        # (problems.erasure.erase_chat) и срок хранения (purge_expired).
        t.deleted_at = timezone.now()
        t.save(update_fields=['deleted_at'])
    else:
        return JsonResponse({'error': 'Не знаю такого действия.'}, status=400)
    return JsonResponse({'ok': True, 'thread': _card(t, _visible_titles([t.problem_id]))})


@require_GET
def api_quota(request):
    """Остаток лимитов на сутки, месяц, тяжёлые запросы и фото."""
    stop = _gate(request)
    if stop:
        return stop
    return JsonResponse({'quota': quota.state(request.user)})


@require_http_methods(['GET', 'POST'])
def api_memory(request):
    """Что помощник помнит об ученике. GET: свои заметки; POST: стереть одну {id} или все {all: true}.

    Только свои: и список, и стирание идут по `request.user`, чужой номер просто ничего не стирает.
    """
    stop = _gate(request)
    if stop:
        return stop
    if not memory.enabled():
        raise Http404
    if request.method == 'POST':
        data = _body(request)
        if data.get('all') is True:
            memory.forget(request.user)
        elif data.get('id'):
            memory.forget(request.user, [data['id']])
        else:
            return JsonResponse({'error': 'Не указано, что стереть.'}, status=400)
    return JsonResponse({'notes': memory.notes(request.user, memory.KEEP)})
