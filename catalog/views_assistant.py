"""Единый олимпиадный помощник: реплика и привязка к задаче (ADR 0182).

Главная шлёт сюда реплики окна помощника, когда флаг `WECO_ASSISTANT`
пускает этого человека (`policy.enabled`). Карточка задачи ходит прежним
адресом `api_chat`: `chat.answer` сам передаёт реплику в тот же сервис.
Выключенный флаг — оба адреса 404, главная остаётся формой поиска.
"""
import json

from django.http import Http404, JsonResponse
from django.views.decorators.http import require_POST

from legal.guards import ai_consent_required

from . import chat
from .assistant import agent, context, fragment, policy, service, source_check, stream


def _body(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _gate(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Войди, чтобы спросить помощника.'}, status=403)
    if not policy.enabled(request.user):
        raise Http404
    return None


@require_POST
@ai_consent_required
def api_assistant_turn(request):
    """Одна реплика с главной. Ответ — JSON сервиса; текст ошибки — в `error`."""
    stop = _gate(request)
    if stop:
        return stop
    data = _body(request)
    data.setdefault('text', data.get('message'))
    try:
        out = service.turn(request.user, data, 'home')
    except service.KeyConflict as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    except service.BadRequest as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    if out.get('error'):
        out['error_kind'] = out.pop('error')
    return JsonResponse(out)


@require_POST
@ai_consent_required
def api_assistant_stream(request):
    """Одна реплика потоком (SSE): главная, окно и карточка задачи (`problem_id`).

    Ошибки входа отвечают обычным JSON до потока; всё остальное — события `agent.Turn.events`.
    Прежний движок потока не умеет: адреса нет, клиент идёт на обычный JSON.
    """
    from .views import last_attempt_for

    stop = _gate(request)
    if stop:
        return stop
    if not agent.enabled():
        raise Http404
    data = _body(request)
    problem, attempt, surface = None, '', 'home'
    if data.get('problem_id'):
        problem = context.visible(int(data['problem_id'])) if str(data['problem_id']).isdigit() else None
        if problem is None:
            return JsonResponse({'error': 'Этой задачи сейчас нет в каталоге.'}, status=404)
        surface = 'card'
        attempt = getattr(last_attempt_for(request.user, problem), 'text', '') or ''
        # Кнопки карточки называют режим по-старому: «теория», «как подступиться», «проверь».
        data.setdefault('explicit_action', chat.CARD_ACTION.get(data.get('mode'), ''))
    if not data.get('turn_uuid'):
        return JsonResponse({'error': 'Нет ключа реплики.'}, status=400)
    try:
        turn = agent.open_turn(request.user, data, surface, problem=problem, attempt=attempt)
    except service.Missing as exc:
        return JsonResponse({'error': str(exc)}, status=404)
    except service.KeyConflict as exc:
        return JsonResponse({'error': str(exc)}, status=409)
    except service.BadRequest as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    return stream.response(turn)


@require_POST
def api_assistant_stop(request):
    """«Остановить»: только свой ход, по ключу реплики."""
    from problems.models_platform import ChatTurn

    stop = _gate(request)
    if stop:
        return stop
    try:
        key = service._uuid(_body(request).get('turn_uuid'), required=True)
    except service.BadRequest as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    pk = ChatTurn.objects.filter(user=request.user, client_uuid=key).values_list('pk', flat=True).first()
    if pk is None:
        raise Http404
    stream.stop(pk)
    return JsonResponse({'ok': True})


@require_POST
@ai_consent_required
def api_assistant_context(request):
    """Привязать разговор к видимой задаче: подписанный указатель и версия условия."""
    stop = _gate(request)
    if stop:
        return stop
    try:
        pk = int(_body(request).get('problem_id') or 0)
    except (TypeError, ValueError):
        pk = 0
    problem = context.visible(pk) if pk else None
    if problem is None:
        return JsonResponse({'error': 'Этой задачи сейчас нет в каталоге.'}, status=404)
    return JsonResponse({**context.issue(request.user, problem), 'task': context.shelf(problem)})


# ─── Режимы только для сотрудников (R8, 20.12.2026) ──────────────────────

@require_POST
def api_source_check(request):
    """«Проверить по источнику»: карточка справочника или адрес организатора.

    Выключенный флаг или не сотрудник — 404, как у самого помощника. Модель не
    участвует, данные человека наружу не уходят: это GET страницы организатора.
    """
    if not source_check.enabled(request.user):
        raise Http404
    data = _body(request)
    question = str(data.get('q') or '')[:300]
    # Тур проверяем ДО любого обращения к сети: на туре запрос не уходит даже в поиск. Только
    # по базе (идущая попытка с таймером): вопрос «проверят ли второй тур» сам говорит о туре,
    # и словесная примета закрыла бы вопрос о правилах ровно там, где он нужен.
    if service.tour_active(request.user):
        return JsonResponse({'error': policy.TOUR_TEXT, 'error_kind': 'tour'}, status=423)
    if question:
        # Продолжение вопроса о той же задаче наследует реквизиты прежнего (R10-мост, P08):
        # в сессии только последний вопрос, который попал в документ, и номер задачи.
        problem = str(data.get('problem_id') or '')[:12]
        prev = request.session.get('source_check_prev') or {}
        previous = prev.get('q', '') if prev.get('p') == problem else ''
        out = source_check.ask(question, season=str(data.get('season') or '')[:9], previous=previous)
        if out.get('document_id'):
            asked = question if source_check.route(question.lower(), question) else previous
            request.session['source_check_prev'] = {'p': problem, 'q': asked[:300]}
        return JsonResponse(out)
    out = source_check.check(source_id=str(data.get('source_id') or '')[:40],
                             url=str(data.get('url') or '')[:500],
                             claim=str(data.get('claim') or '')[:1000],
                             season=str(data.get('season') or '')[:40])
    return JsonResponse(out, status=200 if out['status'] != 'refused' else 400)


def _fragment_gate(request):
    if not fragment.enabled(request.user) or not policy.enabled(request.user):
        raise Http404
    if service.tour_active(request.user):
        # На туре предметной помощи нет: фрагмент не читаем и не проверяем.
        return JsonResponse({'error': policy.TOUR_TEXT, 'error_kind': 'tour'}, status=423)
    return None


@require_POST
@ai_consent_required
def api_fragment_read(request):
    """Шаг 1: картинка фрагмента → распознанная строка или оси и жетон."""
    stop = _fragment_gate(request)
    if stop:
        return stop
    try:
        pk = int(request.POST.get('problem_id') or 0)
    except (TypeError, ValueError):
        pk = 0
    problem = context.visible(pk) if pk else None
    if problem is None:
        return JsonResponse({'error': 'Этой задачи сейчас нет в каталоге.'}, status=404)
    upload = request.FILES.get('image')
    if upload is None or upload.size > fragment.MAX_BYTES:
        return JsonResponse({'error': 'Нужна картинка до 5 МБ.'}, status=400)
    try:
        out = fragment.read(request.user, problem, upload.read(),
                            kind=request.POST.get('kind') or 'line')
    except fragment.Refused as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    return JsonResponse(out)


@require_POST
@ai_consent_required
def api_fragment_check(request):
    """Шаг 2: «Верно» или исправленная строка → проверка одного перехода, без баллов."""
    stop = _fragment_gate(request)
    if stop:
        return stop
    data = _body(request)
    saved = fragment.unpack(request.user, str(data.get('token') or ''))
    if saved is None:
        return JsonResponse({'error': 'Фрагмент устарел: покажи его ещё раз.'}, status=400)
    verdict = 'ok' if data.get('verdict') == 'ok' else 'fix'
    line = fragment.line_for_check(saved, verdict, data.get('text'))
    if not line:
        return JsonResponse({'error': 'Пустая строка: исправь распознанное.'}, status=400)
    problem = context.visible(saved['p'])
    if problem is None:
        return JsonResponse({'error': 'Этой задачи сейчас нет в каталоге.'}, status=404)
    if context.revision(problem) != saved.get('r'):
        return JsonResponse({'error': 'Условие изменилось: покажи фрагмент заново.'}, status=409)
    if not fragment.spend(str(data.get('token'))):
        return JsonResponse({'error': 'Этот фрагмент уже проверен: покажи его заново.'}, status=409)
    spec = fragment.step_for(problem)
    if spec is not None:
        # Шаг проверяет код: модель не зовём, баллов нет.
        status, note = fragment.check_step(spec, line, data.get('branch'), True)
        return JsonResponse({'mode': 'step', 'reply': note, 'step_status': status,
                             'fragment': {'line': line, 'verdict': verdict,
                                          'branch': data.get('branch'), 'provider': saved['v']}})
    turn = {'text': 'Проверь один переход в этой строке: %s' % line,
            'explicit_action': 'check', 'thread_id': data.get('thread_id')}
    try:
        out = service.turn(request.user, turn, 'card', problem=problem, attempt=line)
    except service.BadRequest as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    if out.get('error'):
        out['error_kind'] = out.pop('error')
    out['fragment'] = {'line': line, 'verdict': verdict, 'provider': saved['v']}
    return JsonResponse(out)
