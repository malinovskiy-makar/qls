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

from .assistant import context, policy, service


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
    return JsonResponse(context.issue(request.user, problem))
