"""Поток ответа помощника: SSE, места для одновременных ответов, кнопка «Остановить» (22.12.2026).

Каждый поток занимает один из 32 потоков gunicorn (4 воркера по 8) до полутора минут, поэтому
одновременных ответов не больше `ASSISTANT_STREAMS_MAX`. Места лежат в общем кэше (Redis на
сервере) и освобождаются сами по сроку, даже если воркер упал.
"""
import json

from django.conf import settings
from django.core.cache import cache
from django.http import StreamingHttpResponse

SLOT_SECONDS = 120
STOP_SECONDS = 180


def take_slot(owner):
    """Занять место: ключ или None, если все заняты."""
    for n in range(int(getattr(settings, 'ASSISTANT_STREAMS_MAX', 12))):
        key = 'assistant:stream:%d' % n
        if cache.add(key, owner, SLOT_SECONDS):
            return key, owner
    return None


def free_slot(slot):
    if slot and cache.get(slot[0]) == slot[1]:
        cache.delete(slot[0])


def stop(turn_id):
    """Ученик нажал «Остановить»: ход увидит это на ближайшем куске или тике."""
    cache.set('assistant:stop:%s' % turn_id, 1, STOP_SECONDS)


def stopped(turn_id):
    return bool(cache.get('assistant:stop:%s' % turn_id))


def encode(name, payload):
    """Событие SSE. Сердцебиение идёт комментарием: клиент его не видит, nginx не рвёт связь."""
    if name == 'beat':
        return b': beat\n\n'
    return ('event: %s\ndata: %s\n\n' % (name, json.dumps(payload, ensure_ascii=False))).encode('utf-8')


def response(turn):
    def body():
        events = turn.events()
        try:
            yield b': open\n\n'
            for name, payload in events:
                yield encode(name, payload)
        finally:
            events.close()  # закрытая вкладка: ход сохраняет, что успел, и отпускает модель

    out = StreamingHttpResponse(body(), content_type='text/event-stream; charset=utf-8')
    out['Cache-Control'] = 'no-cache, no-transform'
    out['X-Accel-Buffering'] = 'no'
    return out
