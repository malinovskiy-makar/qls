"""Обычный текст, уровень рассуждения и картинки у западных и посреднических поставщиков (28.12.2026)."""
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from problems.ai import providers

PAGE = ('image/jpeg', b'\xff\xd8page')


class PlainEffortImagesTests(SimpleTestCase):
    def anthropic(self, model='claude-opus-5-6', plain=True, effort='medium', stop='end_turn'):
        create = mock.Mock(return_value=SimpleNamespace(
            usage=SimpleNamespace(input_tokens=1, output_tokens=2), stop_reason=stop,
            content=[SimpleNamespace(type='thinking', thinking=''), SimpleNamespace(type='text', text='ok')]))
        module = mock.MagicMock()
        module.Anthropic.return_value.messages.create = create
        for name in ('APITimeoutError', 'APIConnectionError', 'RateLimitError', 'APIStatusError'):
            setattr(module, name, type(name, (Exception,), {}))
        with mock.patch.dict('sys.modules', anthropic=module), mock.patch.dict('os.environ', ANTHROPIC_API_KEY='test'):
            with providers.reasoning(effort):
                if plain:
                    with providers.plain_text():
                        reply = providers.AnthropicProvider().complete(['S'], 'T', None, model, 100, images=[PAGE])
                else:
                    reply = providers.AnthropicProvider().complete(['S'], 'T', {'type': 'object'}, model, 100)
        self.assertEqual(reply.text, 'ok')
        return create.call_args.kwargs

    def test_claude_plain_text_has_effort_and_no_schema(self):
        sent = self.anthropic()
        self.assertEqual(sent['output_config'], {'effort': 'medium'})
        self.assertEqual([b['type'] for b in sent['messages'][0]['content']], ['image', 'text'])

    def test_claude_schema_stays_without_explicit_effort(self):
        self.assertEqual(self.anthropic(plain=False, effort='')['output_config'],
                         {'format': {'type': 'json_schema', 'schema': {'type': 'object'}}})

    def test_haiku_4_never_gets_effort(self):
        self.assertNotIn('output_config', self.anthropic(model='claude-haiku-4-5'))

    def test_claude_refusal_is_not_an_empty_answer(self):
        with self.assertRaises(providers.ProviderError) as caught:
            self.anthropic(stop='refusal')
        self.assertEqual(caught.exception.kind, 'refused')

    def chat(self, provider, key):
        create = mock.Mock(return_value=SimpleNamespace(usage=None, choices=[]))
        with mock.patch('openai.OpenAI') as client, mock.patch.dict('os.environ', {key: 'test'}):
            client.return_value.chat.completions.create = create
            with providers.reasoning('low'), providers.plain_text():
                provider.complete(['S'], 'T', None, 'm', 100, images=[PAGE])
        return create.call_args.kwargs

    def test_deepseek_and_openrouter_send_pages_as_plain_text_calls(self):
        for provider, key in ((providers.DeepSeekProvider(), 'DEEPSEEK_API_KEY'),
                              (providers.OpenRouterProvider(), 'OPENROUTER_API_KEY')):
            with self.subTest(provider.name):
                sent = self.chat(provider, key)
                self.assertNotIn('response_format', sent)
                self.assertEqual(sent['messages'][0]['content'], 'S')
                self.assertEqual([b['type'] for b in sent['messages'][1]['content']], ['text', 'image_url'])
        self.assertEqual(sent['extra_body'], {'usage': {'include': True}, 'reasoning': {'effort': 'low'}})

    def test_openai_plain_text_has_no_schema(self):
        create = mock.Mock(return_value=SimpleNamespace(usage=None, output_text='ok', output=[]))
        with mock.patch('openai.OpenAI') as client, mock.patch.dict('os.environ', OPENAI_API_KEY='test'):
            client.return_value.responses.create = create
            with providers.reasoning('low'), providers.plain_text():
                providers.OpenAIProvider().complete(['S'], 'T', None, 'gpt-6-luna', 100, images=[PAGE])
        self.assertNotIn('text', create.call_args.kwargs)
        self.assertEqual(create.call_args.kwargs['reasoning'], {'effort': 'low'})
