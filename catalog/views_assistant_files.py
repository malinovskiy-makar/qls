"""Файлы разговора с помощником: загрузка, удаление, съёмка с телефона, оценка ответа (22.12.2026).

Сам файл отдаёт только `chat_files.chat_attachment` (владельцу и сотруднику). Здесь его лишь
принимают. Телефон по одноразовой ссылке не вошёл в аккаунт и получает ровно одно право: добавить
страницы в тот разговор, из которого ссылку открыли.
"""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from legal.guards import ai_consent_missing, ai_consent_required

from .assistant import files, policy, qr, service
from .views_assistant import _body, _gate


def _files_gate(request):
    stop = _gate(request)
    if stop:
        return stop
    if not files.enabled():
        raise Http404
    if service.tour_active(request.user):
        return JsonResponse({'error': policy.TOUR_TEXT, 'error_kind': 'tour'}, status=423)
    return None


def _thread(value):
    try:
        return service._uuid(value, required=True)
    except service.BadRequest:
        return None


@require_http_methods(['GET', 'POST'])
@ai_consent_required
def api_files(request):
    """POST: файл в разговор, в ответ его страницы. GET: ещё не отправленные страницы разговора."""
    stop = _files_gate(request)
    if stop:
        return stop
    thread = _thread((request.POST if request.method == 'POST' else request.GET).get('thread_id'))
    if thread is None:
        return JsonResponse({'error': 'Нет номера разговора.'}, status=400)
    if request.method == 'POST':
        try:
            files.add(request.user, thread, request.FILES.getlist('file')[:files.WORK_MAX] or [None])
        except files.Refused as exc:
            return JsonResponse({'error': str(exc)}, status=400)
    return JsonResponse({'files': [files.card(f) for f in files.unsent(request.user, thread)]})


@require_POST
def api_file_delete(request, pk):
    """Удалить свою страницу: и до отправки, и после. Чужая и несуществующая одинаково 404."""
    from problems.models_platform import ChatAttachment

    stop = _gate(request)
    if stop:
        return stop
    row = ChatAttachment.objects.filter(pk=pk, user=request.user, thread__isnull=False).first()
    if row is None:
        raise Http404
    files.remove(row)
    return JsonResponse({'ok': True})


@require_POST
@ai_consent_required
def api_photo_link(request):
    """Ссылка для телефона и её QR-код."""
    stop = _files_gate(request)
    if stop:
        return stop
    thread = _thread(_body(request).get('thread_id'))
    if thread is None:
        return JsonResponse({'error': 'Нет номера разговора.'}, status=400)
    url = request.build_absolute_uri(reverse('assistant_photo', args=[files.make_link(request.user, thread)]))
    return JsonResponse({'url': url, 'qr': qr.svg(url), 'seconds': files.LINK_SECONDS})


@never_cache
@require_http_methods(['GET', 'POST'])
def assistant_photo(request, token):
    """Страница съёмки на телефоне. Устаревшая, использованная и выдуманная ссылка: 404."""
    link = files.read_link(token)
    owner = get_user_model().objects.filter(pk=link['user'], is_active=True).first() if link else None
    if owner is None or not files.enabled() or not policy.enabled(owner) or ai_consent_missing(owner) or service.tour_active(owner):
        return render(request, 'catalog/assistant_photo.html', {'gone': True}, status=404)
    if request.method == 'GET':
        return render(request, 'catalog/assistant_photo.html', {'limit': files.WORK_MAX})
    lock = 'assistant:photo:busy:%s' % token
    if not cache.add(lock, 1, 60):
        return JsonResponse({'error': 'Фото уже отправляются.'}, status=409)
    try:
        rows = files.add(owner, link['thread'], request.FILES.getlist('file')[:files.WORK_MAX] or [None])
        files.burn_link(token)
    except files.Refused as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    finally:
        cache.delete(lock)
    return JsonResponse({'ok': True, 'pages': len(rows)})


@require_POST
def api_rate(request):
    """«Полезно» или «Не то» под своим ответом, можно с комментарием; пустая строка снимает и то и другое."""
    from problems.models_platform import ChatTurn

    stop = _gate(request)
    if stop:
        return stop
    data = _body(request)
    key, rating = _thread(data.get('turn_uuid')), data.get('rating')
    if key is None or rating not in ('up', 'down', ''):
        return JsonResponse({'error': 'Не понял оценку.'}, status=400)
    fields = {'rating': rating}
    if not rating:
        fields['rating_text'] = ''
    elif isinstance(data.get('comment'), str):
        fields['rating_text'] = data['comment'].strip()[:500]
    if not ChatTurn.objects.filter(user=request.user, client_uuid=key).update(**fields):
        raise Http404
    return JsonResponse({'ok': True})
