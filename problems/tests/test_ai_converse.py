"""Поток и инструменты в слое ИИ: `core.converse` и `converse` поставщиков (22.12.2026).

Сети нет: у поставщиков подменяется клиент openai, у остального — подменный поставщик со сценарием
(`AI_FAKE_SCRIPT`).
"""
import threading
import time
from types import SimpleNamespace as NS
from unittest import mock

from django.test import TestCase, override_settings

from problems.ai import core, providers
from problems.models import AiUsageLog

PRICES = {'glm-5.4': (1.40, 0.26, 4.40)}


def chunk(content=None, reasoning=None, tools=None, finish=None, usage=None):
    delta = NS(content=content, reasoning_content=reasoning, tool_calls=tools)
    return NS(choices=[NS(delta=delta, finish_reason=finish)], usage=usage)


def tool(index, id=None, name=None, args=None):
    return NS(index=index, id=id, function=NS(name=name, arguments=args))


USAGE = NS(prompt_tokens=1000, completion_tokens=200,
           prompt_tokens_details=NS(cached_tokens=600), completion_tokens_details=NS(reasoning_tokens=50))


class FakeStream(list):
    closed = False

    def close(self):
        self.closed = True


class _StreamTests(TestCase):
    provider, model = providers.GLMProvider, 'glm-5.4'

    def talk(self, chunks, messages=None, model=None, **extra):
        stream = FakeStream(chunks)
        client = mock.Mock()
        client.chat.completions.create.return_value = stream
        with mock.patch('openai.OpenAI', return_value=client) as made, \
                mock.patch.object(self.provider, 'api_key', return_value='k'):
            out = list(self.provider().converse(
                messages or [{'role': 'user', 'content': 'х'}], extra.pop('tools', None),
                model or self.model, 500, **extra))
        self.kwargs = client.chat.completions.create.call_args.kwargs
        self.client_kwargs = made.call_args.kwargs
        return out


class GlmStreamTests(_StreamTests):
    def test_text_goes_out_byte_for_byte(self):
        parts = ['Пусть $\\be', 'ta = \\frac{1}', '{2}$, а $\\nu$', '\n\n| Q | \\text{P} |']
        out = self.talk([chunk(content=p) for p in parts] + [chunk(finish='stop', usage=USAGE)])
        self.assertEqual([v for k, v in out if k == 'text'], parts)
        reply = out[-1][1]
        self.assertEqual(reply.text, ''.join(parts))
        self.assertEqual((reply.input_tokens, reply.cache_read_tokens, reply.output_tokens), (400, 600, 200))
        self.assertEqual(reply.finish, 'stop')

    def test_tool_call_is_glued_from_pieces_and_reasoning_is_kept_whole(self):
        out = self.talk([chunk(reasoning='думаю '), chunk(reasoning='дальше'),
                         chunk(tools=[tool(0, 'c1', 'search_tasks', '{"cou')]),
                         chunk(tools=[tool(0, None, None, 'nt": 3}')]),
                         chunk(tools=[tool(1, 'c2', 'calculate', '{}')]),
                         chunk(finish='tool_calls', usage=USAGE)], tools=[{'type': 'function'}])
        reply = out[-1][1]
        self.assertEqual(reply.tool_calls, [{'id': 'c1', 'name': 'search_tasks', 'arguments': '{"count": 3}'},
                                            {'id': 'c2', 'name': 'calculate', 'arguments': '{}'}])
        self.assertEqual(reply.reasoning, 'думаю дальше')
        # Рассуждение идёт только отдельным видом кусков и в текст ответа не попадает.
        self.assertEqual({kind for kind, value in out[:-1] if 'думаю' in str(value)}, {'think'})
        self.assertNotIn('думаю', reply.text)

    def test_request_follows_the_documented_contract(self):
        self.talk([chunk(content='а', finish='stop')], tools=[{'type': 'function'}], effort='high', timeout=9)
        self.assertTrue(self.kwargs['stream'])
        self.assertEqual(self.kwargs['timeout'], 9)
        self.assertEqual(self.kwargs['extra_body'], {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high',
                                                     'tool_stream': True})
        self.assertEqual(self.client_kwargs['max_retries'], 0)

    def test_missing_usage_is_estimated_not_zero(self):
        reply = self.talk([chunk(content='ответ ' * 50, finish='stop')])[-1][1]
        self.assertTrue(reply.estimated)
        self.assertGreater(reply.output_tokens, 100)

    def test_network_error_finish_is_a_failure(self):
        with self.assertRaises(providers.ProviderError):
            self.talk([chunk(content='нач'), chunk(finish='network_error')])

    def test_thinking_is_switched_off_only_where_the_model_allows_it(self):
        done = [chunk(content='а', finish='stop')]
        self.talk(done, model='glm-4.7-flashx', effort='none')
        self.assertEqual(self.kwargs['extra_body'], {'thinking': {'type': 'disabled'}})
        self.talk(done, model='glm-5.4', effort='none')
        self.assertEqual(self.kwargs['extra_body'], {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low'})


TOOLS = [{'type': 'function'}]
HISTORY = [{'role': 'system', 'content': 'с'}, {'role': 'user', 'content': 'в'},
           {'role': 'assistant', 'content': 'прошлый ответ'},
           {'role': 'assistant', 'content': '', 'reasoning_content': 'мысль', 'tool_calls': []}]


class MoonshotStreamTests(_StreamTests):
    provider, model = providers.MoonshotProvider, 'kimi-k3.1-pro'

    def test_request_follows_the_documented_contract(self):
        usage = NS(prompt_tokens=1000, cached_tokens=600, completion_tokens=200, completion_tokens_details=None)
        out = self.talk([chunk(reasoning='думаю'), chunk(content='ответ', finish='stop'), NS(choices=[], usage=usage)],
                        messages=HISTORY, tools=TOOLS, effort='medium')
        self.assertEqual(self.client_kwargs['base_url'], 'https://api.moonshot.ai/v1')
        self.assertEqual(self.kwargs['extra_body'], {'reasoning_effort': 'low'})
        self.assertEqual(self.kwargs['max_completion_tokens'], 500)
        self.assertFalse({'max_tokens', 'temperature'} & set(self.kwargs))
        self.assertEqual([m.get('reasoning_content') for m in self.kwargs['messages']], [None, None, '', 'мысль'])
        reply = out[-1][1]
        self.assertEqual((reply.text, reply.input_tokens, reply.cache_read_tokens, reply.output_tokens), ('ответ', 400, 600, 200))


class DeepSeekStreamTests(_StreamTests):
    provider, model = providers.DeepSeekProvider, 'deepseek-flash'

    def test_first_byte_text_and_cached_tokens(self):
        usage = NS(prompt_tokens=1000, prompt_cache_hit_tokens=600, completion_tokens=200,
                   completion_tokens_details=NS(reasoning_tokens=50))
        out = self.talk([chunk(reasoning='думаю'), chunk(content='ответ', finish='stop'), NS(choices=[], usage=usage)],
                        tools=TOOLS)
        self.assertEqual([k for k, _ in out], ['first', 'think', 'text', 'end'])
        reply = out[-1][1]
        self.assertEqual((reply.input_tokens, reply.cache_read_tokens, reply.output_tokens), (400, 600, 200))
        self.assertFalse(reply.estimated)
        self.assertEqual(self.kwargs['stream_options'], {'include_usage': True})

    def test_thinking_with_tools_returns_reasoning_of_every_past_answer(self):
        self.talk([chunk(content='а', finish='stop')], messages=HISTORY, tools=TOOLS, effort='high')
        self.assertEqual(self.kwargs['extra_body'], {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'})
        self.assertEqual([m.get('reasoning_content') for m in self.kwargs['messages']], [None, None, '', 'мысль'])
        self.assertNotIn('reasoning_content', HISTORY[2])   # чужой список не правим

    def test_thinking_off(self):
        self.talk([chunk(content='а', finish='stop')], messages=HISTORY, tools=TOOLS, effort='none')
        self.assertEqual(self.kwargs['extra_body'], {'thinking': {'type': 'disabled'}})
        self.assertEqual(self.kwargs['messages'], HISTORY)

    def test_overloaded_service_is_a_failure(self):
        with self.assertRaises(providers.ProviderError):
            self.talk([chunk(content='нач'), chunk(finish='insufficient_system_resource')])


class OpenRouterStreamTests(_StreamTests):
    provider, model = providers.OpenRouterProvider, 'qwen/qwen3.8-flash'

    def test_reasoning_field_tools_and_price(self):
        usage = NS(prompt_tokens=1000, completion_tokens=200, cost=0.002,
                   prompt_tokens_details=NS(cached_tokens=0), completion_tokens_details=NS(reasoning_tokens=9))
        thought = NS(choices=[NS(delta=NS(content='', reasoning='мысль', tool_calls=None), finish_reason=None)],
                     usage=None)
        out = self.talk([thought, chunk(tools=[tool(0, 'c1', 'search_tasks', '{}')], finish='tool_calls'),
                         NS(choices=[], usage=usage)], tools=TOOLS, effort='low')
        reply = out[-1][1]
        self.assertEqual((reply.reasoning, reply.cost_usd), ('мысль', 0.002))
        self.assertEqual(reply.tool_calls, [{'id': 'c1', 'name': 'search_tasks', 'arguments': '{}'}])
        self.assertEqual(self.kwargs['extra_body'], {'usage': {'include': True}, 'reasoning': {'effort': 'low'}})

    def test_thinking_off(self):
        self.talk([chunk(content='а', finish='stop')], effort='none')
        self.assertEqual(self.kwargs['extra_body']['reasoning'], {'enabled': False})


@override_settings(AI_PRICES=PRICES, AI_DAILY_COST_CAPS={})
class ConverseTests(TestCase):
    def talk(self, script, **extra):
        with override_settings(AI_FAKE_SCRIPT=script):
            yield from core.converse('assistant', [{'role': 'user', 'content': 'вопрос'}], None, None,
                                     provider=providers.FakeProvider(), model='glm-5.4', max_tokens=100, **extra)

    def test_usage_is_logged_once_per_round(self):
        out = list(self.talk(lambda m, t: ['Привет, ', 'мир']))
        self.assertEqual([v for k, v in out if k == 'text'], ['Привет, ', 'мир'])
        self.assertEqual(out[-1][0], 'end')
        self.assertEqual(AiUsageLog.objects.filter(kind='assistant', ok=True).count(), 1)

    def test_silence_gives_ticks(self):
        """Пока модель молчит, вызывающий получает тики: сердцебиение и срок хода идут по ним."""
        out = list(self.talk(lambda m, t: [lambda: time.sleep(0.25), 'готово'], tick=0.05))
        self.assertGreaterEqual(sum(k == 'tick' for k, _ in out), 2)

    def test_stopping_logs_an_estimate_and_ends_the_worker(self):
        talk = self.talk(lambda m, t: ['слово '] * 5000, tick=0.05)
        next(p for p in talk if p[0] == 'text')
        talk.close()
        row = AiUsageLog.objects.get(kind='assistant')
        self.assertFalse(row.ok)
        self.assertGreater(row.cost_usd, 0)
        self.assertIn('оценка', row.note)
        time.sleep(0.2)
        self.assertFalse([t for t in threading.enumerate() if t.name == 'ai-stream'])

    def test_failure_before_the_first_byte(self):
        with self.assertRaises(core.AiUnavailable) as got:
            list(self.talk(lambda m, t: [providers.ProviderError('Сервис перегружен', kind='limit')]))
        self.assertEqual(got.exception.billed, 'none')

    def test_break_in_the_middle_is_paid_by_estimate(self):
        with self.assertRaises(core.AiUnavailable) as got:
            list(self.talk(lambda m, t: ['начало ответа', providers.ProviderError('обрыв')]))
        self.assertEqual(got.exception.billed, 'logged')
        self.assertGreater(AiUsageLog.objects.get(kind='assistant').cost_usd, 0)

    @override_settings(AI_DAILY_COST_CAPS={'assistant': 0})
    def test_daily_cap_blocks_before_the_call(self):
        seen = []
        with self.assertRaises(core.AiUnavailable) as got:
            list(self.talk(lambda m, t: seen.append(1) or ['а']))
        self.assertEqual((got.exception.kind, seen), ('budget', []))
