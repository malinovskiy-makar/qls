"""Перевод разговора помощника в Messages API и обратно (problems/ai/claude_talk.py). Сети и пакета anthropic не нужно."""
import json
from types import SimpleNamespace as NS

from django.test import SimpleTestCase

from problems.ai import claude_talk, talk

TOOLS = [{'type': 'function', 'function': {'name': 'calculate', 'description': 'Счёт', 'parameters': {'type': 'object'}}}]
THOUGHT = {'type': 'thinking', 'thinking': '', 'signature': 'sig'}
PAGE = {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,QUJD'}}


def called(id, name='calculate', arguments='{"x": 1}'):
    return {'id': id, 'type': 'function', 'function': {'name': name, 'arguments': arguments}}


class RequestTests(SimpleTestCase):
    HISTORY = [{'role': 'system', 'content': 'Правила'}, {'role': 'user', 'content': [{'type': 'text', 'text': 'Проверь'}, PAGE]},
               {'role': 'assistant', 'content': '', 'reasoning_content': json.dumps([THOUGHT]), 'tool_calls': [called('a'), called('b')]},
               {'role': 'tool', 'tool_call_id': 'a', 'content': '{"ok": 1}'}, {'role': 'tool', 'tool_call_id': 'b', 'content': ''},
               {'role': 'user', 'content': 'Продолжай'}]

    def test_history_with_tools_and_a_page(self):
        system, said, specs, choice = claude_talk.request(self.HISTORY, TOOLS)
        self.assertEqual((system[0]['text'], system[0]['cache_control']), ('Правила', {'type': 'ephemeral'}))
        self.assertEqual([m['role'] for m in said], ['user', 'assistant', 'user'])
        self.assertEqual(said[0]['content'][1]['source'], {'type': 'base64', 'media_type': 'image/jpeg', 'data': 'QUJD'})
        self.assertEqual(said[1]['content'][0], THOUGHT)              # рассуждение возвращается как пришло
        self.assertEqual(said[1]['content'][1]['input'], {'x': 1})
        # Оба ответа инструментов и слова сервера одним сообщением.
        self.assertEqual([b['type'] for b in said[2]['content']], ['tool_result', 'tool_result', 'text'])
        self.assertEqual((specs[0]['input_schema'], choice), ({'type': 'object'}, {'type': 'auto'}))

    def test_last_round_without_tools_still_names_the_used_ones(self):
        _, _, specs, choice = claude_talk.request(self.HISTORY, None)
        self.assertEqual(([s['name'] for s in specs], choice), (['calculate'], {'type': 'none'}))
        self.assertEqual(claude_talk.request([{'role': 'user', 'content': 'х'}], None)[2:], ([], None))

    def test_odd_history_is_put_in_order(self):
        said = claude_talk.request([{'role': 'assistant', 'content': 'хвост'}, {'role': 'user', 'content': 'вопрос'},
                                    {'role': 'assistant', 'content': 'ответ', 'reasoning_content': 'слова другой модели',
                                     'tool_calls': [called('a', arguments='{битое')]}], TOOLS)[1]
        self.assertEqual([m['role'] for m in said], ['user', 'assistant'])
        self.assertEqual([b['type'] for b in said[1]['content']], ['text', 'tool_use'])
        self.assertEqual(said[1]['content'][1]['input'], {})


class ReadTests(SimpleTestCase):
    def test_events_become_pieces(self):
        def delta(index, **kw):
            return NS(type='content_block_delta', index=index, delta=NS(**kw))
        events = [
            NS(type='message_start', message=NS(usage=NS(input_tokens=10, output_tokens=1, cache_creation_input_tokens=5, cache_read_input_tokens=7))),
            NS(type='content_block_start', index=0, content_block=NS(type='thinking')), delta(0, type='signature_delta', signature='sig'),
            NS(type='content_block_start', index=1, content_block=NS(type='text')), delta(1, type='text_delta', text='Счи'),
            delta(1, type='text_delta', text='таю'),
            NS(type='content_block_start', index=2, content_block=NS(type='tool_use', id='t1', name='calculate')),
            delta(2, type='input_json_delta', partial_json='{"x"'), delta(2, type='input_json_delta', partial_json=': 1}'),
            NS(type='message_delta', delta=NS(stop_reason='tool_use'), usage=NS(output_tokens=40)), NS(type='message_stop')]
        got, usage = talk.Collector(), {}
        pieces = list(claude_talk.read(events, got, usage))
        self.assertEqual([v for k, v in pieces if k == 'text'], ['Счи', 'таю'])
        self.assertEqual(pieces[0], ('first', None))
        self.assertEqual(got.calls(), [{'id': 't1', 'name': 'calculate', 'arguments': '{"x": 1}'}])
        self.assertEqual(json.loads(got.reasoning[0]), [THOUGHT])
        self.assertEqual(got.finish, 'tool_calls')
        self.assertEqual(usage, {'input_tokens': 10, 'output_tokens': 40, 'cache_write_tokens': 5, 'cache_read_tokens': 7})

    def test_unknown_end_is_a_break(self):
        got = talk.Collector()
        list(claude_talk.read([NS(type='message_delta', delta=NS(stop_reason='schema_enforcement_failed'), usage=NS(output_tokens=1))], got, {}))
        self.assertEqual(got.finish, 'error')
