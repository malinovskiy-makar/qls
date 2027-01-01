"""Разговор с инструментами на Claude: тот же контракт кусков, что у остальных поставщиков (`talk.py`), 28.12.2026.

Помощник говорит на формате `chat.completions`: роли system/user/assistant/tool, картинки `image_url`, вызовы
`tool_calls`. Здесь он переводится в Messages API и обратно. Рассуждение Claude возвращаем ему вместе с подписью, как
пришло: блоки лежат строкой JSON в `reasoning_content`. Набор инструментов у нас меняется от круга к кругу, а блок
привязан к прежнему набору, поэтому просим сервер такой блок отбросить, а не отвечать отказом (`drop_block`).
"""
import json

from . import talk

BETAS = ['thinking-binding-controls-2026-08-01']
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
#: Причины конца: их словами остальных поставщиков. Всё остальное считаем обрывом.
FINISH = {'end_turn': 'stop', 'stop_sequence': 'stop', 'tool_use': 'tool_calls', 'max_tokens': 'length', 'refusal': 'sensitive'}


def _parts(content):
    """Содержимое сообщения → блоки Claude. Пустой текст он не принимает."""
    if isinstance(content, str):
        return [{'type': 'text', 'text': content}] if content.strip() else []
    out = []
    for part in content or []:
        if part.get('type') == 'text' and part['text'].strip():
            out.append({'type': 'text', 'text': part['text']})
        elif part.get('type') == 'image_url':
            head, _, data = part['image_url']['url'].partition(';base64,')
            out.append({'type': 'image', 'source': {'type': 'base64', 'media_type': head.removeprefix('data:'), 'data': data}})
    return out


def _thoughts(text):
    """Блоки рассуждения прошлого круга. Чужое рассуждение (простой текст другой модели) пропускаем."""
    try:
        blocks = json.loads(text or '[]')
    except ValueError:
        return []
    return blocks if isinstance(blocks, list) else []


def _input(arguments):
    try:
        got = json.loads(arguments or '{}')
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def request(messages, tools):
    """(system, messages, tools, tool_choice) для Messages API."""
    system, out, called = [], [], []
    for m in messages:
        role = m['role']
        if role == 'system':
            system += _parts(m['content'])
            continue
        if role == 'tool':
            role, blocks = 'user', [{'type': 'tool_result', 'tool_use_id': m['tool_call_id'], 'content': m['content'] or '{}'}]
        elif role == 'assistant':
            blocks = _thoughts(m.get('reasoning_content')) + _parts(m.get('content'))
            for call in m.get('tool_calls') or []:
                name = call['function']['name']
                called.append(name)
                blocks.append({'type': 'tool_use', 'id': call['id'], 'name': name, 'input': _input(call['function']['arguments'])})
        else:
            blocks = _parts(m['content'])
        if not blocks or role == 'assistant' and not out:
            continue                                   # разговор начинается с ученика
        if out and out[-1]['role'] == role:
            out[-1]['content'] += blocks               # ответы инструментов обязаны прийти одним сообщением
        else:
            out.append({'role': role, 'content': blocks})
    if system:
        system[-1]['cache_control'] = {'type': 'ephemeral'}
    if tools:
        specs = [{'name': t['function']['name'], 'description': t['function'].get('description', ''),
                  'input_schema': t['function']['parameters']} for t in tools]
        return system, out, specs, {'type': 'auto'}
    if called:                                         # вызовы в истории есть, а новых не даём: описания всё равно нужны
        return system, out, [{'name': n, 'input_schema': {'type': 'object'}} for n in dict.fromkeys(called)], {'type': 'none'}
    return system, out, [], None


def read(stream, got, usage):
    """События потока → куски `talk`. Расход складывается в `usage`."""
    thoughts, first = {}, True
    for event in stream:
        if first:
            first = False
            yield ('first', None)
        kind = event.type
        if kind == 'message_start':
            _count(usage, event.message.usage)
        elif kind == 'content_block_start':
            block = event.content_block
            if block.type == 'tool_use':
                got.call(event.index, block.id, block.name)
            elif block.type == 'thinking':
                thoughts[event.index] = {'type': 'thinking', 'thinking': '', 'signature': ''}
            elif block.type == 'redacted_thinking':
                thoughts[event.index] = {'type': 'redacted_thinking', 'data': block.data}
        elif kind == 'content_block_delta':
            delta = event.delta
            if delta.type == 'text_delta':
                got.text.append(delta.text)
                yield ('text', delta.text)
            elif delta.type == 'input_json_delta':
                got.call(event.index, arguments=delta.partial_json)
            elif delta.type == 'thinking_delta':
                thoughts[event.index]['thinking'] += delta.thinking
                yield ('think', None)
            elif delta.type == 'signature_delta':
                thoughts[event.index]['signature'] += delta.signature
                yield ('think', None)
        elif kind == 'message_delta':
            got.finish = FINISH.get(event.delta.stop_reason or '', 'error')
            _count(usage, event.usage)
    if thoughts and got.calls():                       # без вызова инструмента рассуждение обратно не нужно
        got.reasoning = [json.dumps([thoughts[i] for i in sorted(thoughts)], ensure_ascii=False)]


def _count(usage, row):
    """В последнем событии поля расхода накопленные: берём последнее названное число, а не сумму."""
    for ours, theirs in (('input_tokens', 'input_tokens'), ('output_tokens', 'output_tokens'),
                         ('cache_write_tokens', 'cache_creation_input_tokens'), ('cache_read_tokens', 'cache_read_input_tokens')):
        value = getattr(row, theirs, None)
        if value is not None:
            usage[ours] = value


def estimate(messages, tools, got):
    return {'input_tokens': talk.tokens(talk.chars_of(messages, tools)), 'output_tokens': talk.tokens(got.chars())}
