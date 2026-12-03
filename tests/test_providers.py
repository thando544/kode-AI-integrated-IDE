"""Unit tests for the provider contract and Ollama adapter (mocked HTTP)."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from kodex_ide.agent import Agent
from kodex_ide.providers import (
    ChatProvider,
    ChatResponse,
    PROVIDER_DEFAULTS,
    ProviderConfig,
    ProviderError,
    ProviderIdentity,
    create_provider,
    create_provider_from_settings,
    provider_config_from_mapping,
)
from kodex_ide.providers.ollama import DEFAULT_OLLAMA_URL, PROVIDER_ID, OllamaProvider
from kodex_ide.settings import Settings
from kodex_ide.tools import Toolbox

from .fixtures import make_project


class FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode()

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class ContractTests(unittest.TestCase):
    def test_chat_response_as_agent_message_preserves_tool_calls(self):
        tools = [{'function': {'name': 'read_file', 'arguments': {'path': 'a.py'}}}]
        response = ChatResponse(role='assistant', content=None, tool_calls=tools, stats={'eval_count': 3})
        message = response.as_agent_message()
        self.assertEqual(message['role'], 'assistant')
        self.assertIsNone(message['content'])
        self.assertEqual(message['tool_calls'], tools)
        self.assertEqual(message['_stats']['eval_count'], 3)

    def test_chat_response_omits_empty_tool_calls(self):
        message = ChatResponse(role='assistant', content='hi').as_agent_message()
        self.assertEqual(message, {'role': 'assistant', 'content': 'hi'})

    def test_ollama_provider_satisfies_protocol(self):
        self.assertIsInstance(OllamaProvider(), ChatProvider)


class ConfigTests(unittest.TestCase):
    def test_defaults_are_ollama(self):
        cfg = ProviderConfig()
        self.assertEqual(cfg.provider, PROVIDER_ID)
        self.assertEqual(cfg.base_url, DEFAULT_OLLAMA_URL)
        self.assertEqual(cfg.model, 'qwen3:8b')

    def test_unsupported_provider_raises(self):
        with self.assertRaises(ValueError):
            ProviderConfig(provider='openrouter')

    def test_mapping_fills_missing_keys_from_defaults(self):
        cfg = provider_config_from_mapping({'model': 'llama3:8b'})
        self.assertEqual(cfg.provider, PROVIDER_ID)
        self.assertEqual(cfg.base_url, DEFAULT_OLLAMA_URL)
        self.assertEqual(cfg.model, 'llama3:8b')

    def test_factory_builds_ollama(self):
        provider = create_provider(ProviderConfig(base_url='http://127.0.0.1:9999'))
        self.assertIsInstance(provider, OllamaProvider)
        self.assertEqual(provider.base_url, 'http://127.0.0.1:9999')
        self.assertEqual(provider.identity.id, PROVIDER_ID)

    def test_factory_from_settings_mapping(self):
        provider = create_provider_from_settings({'provider': 'ollama', 'provider_url': 'http://localhost:11434', 'model': 'x'})
        self.assertIsInstance(provider, OllamaProvider)
        self.assertEqual(provider.base_url, 'http://localhost:11434')


class SettingsCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'settings.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_old_settings_without_provider_keys_keep_defaults(self):
        self.path.write_text(json.dumps({'theme': 'dracula', 'font_size': 12, 'last_project': '/tmp/p', 'show_chat': True}))
        settings = Settings(self.path)
        self.assertEqual(settings.get('theme'), 'dracula')
        self.assertEqual(settings.get('provider'), PROVIDER_DEFAULTS['provider'])
        self.assertEqual(settings.get('provider_url'), PROVIDER_DEFAULTS['provider_url'])
        self.assertEqual(settings.get('model'), PROVIDER_DEFAULTS['model'])

    def test_provider_values_feed_factory(self):
        settings = Settings(self.path)
        settings.set('provider_url', 'http://127.0.0.1:12345/')
        values = settings.provider_values()
        self.assertEqual(values['provider_url'], 'http://127.0.0.1:12345')
        provider = create_provider_from_settings(values)
        self.assertEqual(provider.base_url, 'http://127.0.0.1:12345')

    def test_unsupported_provider_rejected_on_set(self):
        with self.assertRaises(ValueError):
            Settings(self.path).set('provider', 'openrouter')


class OllamaAdapterTests(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider('http://127.0.0.1:11434')

    def test_identity(self):
        self.assertEqual(self.provider.identity, ProviderIdentity(id='ollama', label='Ollama'))

    def test_build_chat_body_preserves_messages_and_tools(self):
        messages = [{'role': 'user', 'content': 'hi'}]
        tools = [{'type': 'function', 'function': {'name': 'list_dir', 'parameters': {}}}]
        body = self.provider.build_chat_body('qwen3:8b', messages, tools, context=4096, temperature=0.1)
        self.assertEqual(body['model'], 'qwen3:8b')
        self.assertEqual(body['messages'], messages)
        self.assertEqual(body['tools'], tools)
        self.assertFalse(body['stream'])
        self.assertFalse(body['think'])
        self.assertEqual(body['options'], {'num_ctx': 4096, 'temperature': 0.1})

    def test_parse_chat_reply_preserves_tool_calls(self):
        tool_calls = [{'function': {'name': 'read_file', 'arguments': {'path': 'src/a.py'}}}]
        reply = {
            'message': {'role': 'assistant', 'content': '', 'tool_calls': tool_calls},
            'total_duration': 10,
            'prompt_eval_count': 2,
            'eval_count': 4,
        }
        message = self.provider.parse_chat_reply(reply)
        self.assertEqual(message['tool_calls'], tool_calls)
        self.assertEqual(message['role'], 'assistant')
        self.assertEqual(message['_stats']['eval_count'], 4)

    def test_parse_chat_reply_text_only(self):
        message = self.provider.parse_chat_reply({'message': {'role': 'assistant', 'content': 'hello'}})
        self.assertEqual(message['content'], 'hello')
        self.assertNotIn('tool_calls', message)

    def test_parse_missing_message_raises_provider_error(self):
        with self.assertRaises(ProviderError):
            self.provider.parse_chat_reply({'message': None})

    def test_chat_uses_mocked_http(self):
        payload = {
            'message': {
                'role': 'assistant',
                'content': None,
                'tool_calls': [{'function': {'name': 'list_dir', 'arguments': {'path': '.'}}}],
            },
            'eval_count': 1,
        }

        def fake_urlopen(request, timeout=None):
            self.assertIn('/api/chat', request.full_url)
            body = json.loads(request.data.decode())
            self.assertEqual(body['model'], 'qwen3:8b')
            self.assertEqual(body['tools'][0]['function']['name'], 'list_dir')
            return FakeHTTPResponse(payload)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            message = self.provider.chat('qwen3:8b', [{'role': 'user', 'content': 'x'}],
                                         [{'type': 'function', 'function': {'name': 'list_dir'}}])
        self.assertEqual(message['tool_calls'][0]['function']['name'], 'list_dir')
        self.assertEqual(message['_stats']['eval_count'], 1)

    def test_models_uses_mocked_http(self):
        def fake_urlopen(request, timeout=None):
            self.assertIn('/api/tags', request.full_url)
            return FakeHTTPResponse({'models': [{'name': 'qwen3:8b'}, {'name': 'llama3:8b'}]})

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            names = self.provider.models()
        self.assertEqual(names, ['qwen3:8b', 'llama3:8b'])

    def test_http_error_becomes_provider_error(self):
        def boom(*_args, **_kwargs):
            raise urllib.error.HTTPError('http://x', 500, 'err', hdrs=None, fp=io.BytesIO(b'boom'))

        with patch('urllib.request.urlopen', side_effect=boom):
            with self.assertRaises(ProviderError) as ctx:
                self.provider.models()
        self.assertIn('500', str(ctx.exception))
        self.assertNotIn('api_key', str(ctx.exception).lower())

    def test_network_error_becomes_provider_error(self):
        with patch('urllib.request.urlopen', side_effect=urllib.error.URLError('refused')):
            with self.assertRaises(ProviderError) as ctx:
                self.provider.chat('m', [], [])
        self.assertIn('Cannot reach', str(ctx.exception))
        self.assertIn('127.0.0.1:11434', str(ctx.exception))


class MockedProviderAgentTests(unittest.TestCase):
    """Agent.run talks only to ChatProvider; no OllamaClient import required."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.tools = Toolbox(make_project(self.root))
        self.events = []

    def tearDown(self):
        self.tmp.cleanup()

    def test_agent_accepts_protocol_provider(self):
        class StubProvider:
            identity = ProviderIdentity(id='stub', label='Stub')

            def models(self):
                return ['stub']

            def chat(self, model, messages, tools, context=16384, temperature=0.2):
                return {'role': 'assistant', 'content': 'done via provider'}

        agent = Agent(StubProvider(), 'stub', self.tools, lambda *_: True, self.events.append)
        agent.run('hello')
        self.assertTrue(any(e.kind == 'assistant' and 'done via provider' in e.text for e in self.events))
        self.assertEqual(self.events[-1].kind, 'done')

    def test_provider_error_surfaces_as_agent_error(self):
        class FailingProvider:
            identity = ProviderIdentity(id='fail', label='Fail')

            def models(self):
                return []

            def chat(self, *args, **kwargs):
                raise ProviderError('upstream failed')

        Agent(FailingProvider(), 'x', self.tools, lambda *_: True, self.events.append).run('x')
        self.assertEqual(self.events[-1].kind, 'error')
        self.assertEqual(self.events[-1].text, 'upstream failed')


class ShimTests(unittest.TestCase):
    def test_ollama_module_still_exports_legacy_names(self):
        from kodex_ide import ollama as legacy

        self.assertIs(legacy.OllamaClient, OllamaProvider)
        self.assertIs(legacy.ModelError, ProviderError)
        self.assertEqual(legacy.DEFAULT_URL, DEFAULT_OLLAMA_URL)


if __name__ == '__main__':
    unittest.main()
