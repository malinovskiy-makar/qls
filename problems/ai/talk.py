"""Разговор потоком: общие детали для `core.converse` и поставщиков (22.12.2026).

Поставщик отдаёт куски ответа генератором `converse(...)`:

* `('text', строка)` — текст для ученика, как пришёл, без правок;
* `('think', текст или None)` — модель рассуждает. Не показываем и не храним: ход берёт черновик, только когда на
  раздумье ушло почти всё время. Само рассуждение наружу не идёт: оно лежит только в
  итоговом `Reply.reasoning` и возвращается поставщику в следующем круге инструментов;
* `('end', Reply)` — последний кусок: весь текст, вызовы инструментов, причина конца, расход.

`pump` читает поставщика в отдельном потоке и раз в `tick` секунд отдаёт `('tick', None)`, если
новых кусков нет: по тикам вызывающий шлёт сердцебиение, следит за сроком и кнопкой «Остановить».
В том потоке нет ни одного обращения к базе.
"""
import json
import queue
import socket
import threading

#: Сколько токенов даёт один знак в худшем случае (кириллица, формулы), как в meter.py.
TOKENS_PER_CHAR = 0.6
#: Верхняя оценка одной картинки до 1600 px, в знаках: 1600×1600 точек кусочками 28×28 это
#: 3 265 токенов. Точной формулы для GLM-5.4 в документации нет, сверить на живом замере.
IMAGE_CHARS = 5500


class Collector(object):
    """Складывает куски круга: текст, рассуждение и вызовы инструментов по номеру."""

    def __init__(self):
        self.text, self.reasoning, self.finish = [], [], ''
        self._calls = {}

    def call(self, index, id=None, name=None, arguments=None):
        got = self._calls.setdefault(index, {'id': '', 'name': '', 'arguments': ''})
        got['id'] = got['id'] or (id or '')
        got['name'] += name or ''
        got['arguments'] += arguments or ''

    def calls(self):
        return [dict(c, id=c['id'] or 'call_%d' % i)
                for i, c in sorted(self._calls.items()) if c['name']]

    def chars(self):
        return (sum(map(len, self.text)) + sum(map(len, self.reasoning))
                + sum(len(c['name']) + len(c['arguments']) for c in self._calls.values()))

    def fill(self, reply):
        reply.text = ''.join(self.text)
        reply.reasoning = ''.join(self.reasoning)
        reply.tool_calls = self.calls()
        reply.finish = self.finish
        return reply


def chars_of(messages, tools=None):
    """Длина запроса в знаках: сообщения, описания инструментов и картинки по верхней оценке."""
    total = len(json.dumps(tools, ensure_ascii=False)) if tools else 0
    for m in messages:
        content = m.get('content')
        if isinstance(content, list):
            total += IMAGE_CHARS * sum(part.get('type') == 'image_url' for part in content)
            content = ' '.join(part.get('text') or '' for part in content)
        total += len(content or '') + len(m.get('reasoning_content') or '')
        if m.get('tool_calls'):
            total += len(json.dumps(m['tool_calls'], ensure_ascii=False))
    return total


def tokens(chars):
    return int(chars * TOKENS_PER_CHAR) + 1


class _Failed(object):
    def __init__(self, error):
        self.error = error


_DONE = object()


def hang_up(stream):
    """Оборвать чужой поток: соединение больше ничего не пришлёт, а закроет его тот, кто из него читает.

    ⚠️ Закрывать сокет из другого потока нельзя. Номер сокета освобождается сразу, его получает следующее соединение
    процесса, а поток, который ещё ждёт в чтении, забирает байты оттуда. Так следующий круг падал с «record layer
    failure», и ответ обрывался на полуслове: 2 обрыва на 3 остановленных круга (замер 28.12.2026).
    """
    response = getattr(stream, 'response', None)
    if response is None:
        stream.close()                    # подставной поток в тестах: сокета нет
        return
    if response.is_closed:
        return                            # дочитан: соединение уже в общем запасе, его мог взять другой запрос
    sock = response.extensions['network_stream'].get_extra_info('socket')
    socket.socket.shutdown(sock, socket.SHUT_RDWR)      # именно сокета: у SSLSocket.shutdown ещё и своё состояние


def pump(make, tick=1.0):
    """Куски `make(opened)` и тики. Закрыли генератор — рвём соединение и отпускаем поток.

    `make` получает функцию `opened(stream)`: поставщик отдаёт ей открытое соединение, и его
    можно оборвать отсюда, не дожидаясь следующего куска. Закрывает его сам поставщик, в своём потоке.
    """
    box = queue.Queue()
    stop = threading.Event()
    streams = []

    def work():
        pieces = None
        try:
            pieces = make(streams.append)
            for piece in pieces:
                if stop.is_set():
                    return
                box.put(piece)
        except BaseException as error:  # noqa: BLE001 — ошибку поднимет тот, кто читает
            box.put(_Failed(error))
        finally:
            if pieces is not None and hasattr(pieces, 'close'):
                pieces.close()
            box.put(_DONE)

    threading.Thread(target=work, name='ai-stream', daemon=True).start()
    try:
        while True:
            try:
                piece = box.get(timeout=tick)
            except queue.Empty:
                yield ('tick', None)
                continue
            if piece is _DONE:
                return
            if isinstance(piece, _Failed):
                raise piece.error
            yield piece
    finally:
        stop.set()
        for stream in streams:
            try:
                hang_up(stream)
            except Exception:  # noqa: BLE001 — соединение уже закрыто
                pass
