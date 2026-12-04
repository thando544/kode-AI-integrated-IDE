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
    DEFAULT_KODEX_MODEL,
    DEFAULT_KODEX_URL,
    KodexProvider,
    PROVIDER_DEFAULTS,
    ProviderConfig,
    ProviderError,
    ProviderIdentity,
    create_provider,
    create_provider_from_settings,
    provider_config_from_mapping,
)
from kodex_ide.providers.config import SUPPORTED_PROVIDERS
from kodex_ide.providers.kodex import PROVIDER_ID as KODEX_PROVIDER_ID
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

    def test_kodex_provider_satisfies_protocol(self):
        self.assertIsInstance(KodexProvider(), ChatProvider)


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

    def test_factory_builds_kodex(self):
        provider = create_provider(ProviderConfig(
            provider=KODEX_PROVIDER_ID,
            base_url=DEFAULT_KODEX_URL,
            model=DEFAULT_KODEX_MODEL,
        ))
        self.assertIsInstance(provider, KodexProvider)
        self.assertEqual(provider.base_url, DEFAULT_KODEX_URL)
        self.assertEqual(provider.identity.id, KODEX_PROVIDER_ID)

    def test_kodex_mapping_fills_kodex_endpoint_defaults(self):
        cfg = provider_config_from_mapping({'provider': 'kodex'})
        self.assertEqual(cfg.provider, KODEX_PROVIDER_ID)
        self.assertEqual(cfg.base_url, DEFAULT_KODEX_URL)
        self.assertEqual(cfg.model, DEFAULT_KODEX_MODEL)

    def test_supported_providers_include_kodex_and_ollama(self):
        self.assertEqual(SUPPORTED_PROVIDERS, frozenset({PROVIDER_ID, KODEX_PROVIDER_ID}))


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

    def test_settings_accepts_kodex_without_overwriting_ollama_file(self):
        self.path.write_text(json.dumps({
            'theme': 'system',
            'font_size': 11,
            'last_project': '',
            'show_chat': True,
            'provider': 'ollama',
            'provider_url': 'http://127.0.0.1:11434',
            'model': 'qwen3:8b',
        }))
        settings = Settings(self.path)
        self.assertEqual(settings.get('provider'), 'ollama')
        settings.set('provider', 'kodex')
        self.assertEqual(settings.get('provider'), 'kodex')
        # Explicit Ollama URL/model in the file are preserved until the user changes them.
        self.assertEqual(settings.get('provider_url'), 'http://127.0.0.1:11434')
        self.assertEqual(settings.get('model'), 'qwen3:8b')

    def test_kodex_profile_changes_preserve_legacy_ollama_values(self):
        settings = Settings(self.path)
        ollama = settings.provider_values()
        settings.set('provider', 'kodex')
        settings.set('provider_url', 'http://127.0.0.1:9931/v1')
        settings.set('model', 'kodex-model')
        self.assertEqual(settings.get('provider_url'), ollama['provider_url'])
        self.assertEqual(settings.get('model'), ollama['model'])
        settings.set('provider', 'ollama')
        self.assertEqual(settings.provider_values()['provider_url'], ollama['provider_url'])
        self.assertEqual(settings.provider_values()['model'], ollama['model'])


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


class KodexAdapterTests(unittest.TestCase):
    def setUp(self):
        self.provider = KodexProvider(DEFAULT_KODEX_URL)

    def test_identity_branded_kodex(self):
        self.assertEqual(self.provider.identity, ProviderIdentity(id='kodex', label='KODEX'))

    def test_models_parses_v1_models(self):
        def fake_urlopen(request, timeout=None):
            self.assertEqual(request.full_url, DEFAULT_KODEX_URL + '/models')
            self.assertEqual(request.get_method(), 'GET')
            return FakeHTTPResponse({
                'data': [
                    {'id': DEFAULT_KODEX_MODEL},
                    {'id': 'other-model'},
                ],
            })

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            names = self.provider.models()
        self.assertEqual(names, [DEFAULT_KODEX_MODEL, 'other-model'])

    def test_models_http_error_becomes_provider_error(self):
        def boom(*_args, **_kwargs):
            raise urllib.error.HTTPError('http://x', 503, 'err', hdrs=None, fp=io.BytesIO(b'down'))

        with patch('urllib.request.urlopen', side_effect=boom):
            with self.assertRaises(ProviderError) as ctx:
                self.provider.models()
        self.assertIn('503', str(ctx.exception))

    def test_chat_posts_chat_completions_payload(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            self.assertEqual(request.full_url, DEFAULT_KODEX_URL + '/chat/completions')
            body = json.loads(request.data.decode())
            captured['body'] = body
            return FakeHTTPResponse({
                'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}],
                'usage': {'prompt_tokens': 1, 'completion_tokens': 2, 'total_tokens': 3},
            })

        tools = [{'type': 'function', 'function': {'name': 'list_dir', 'parameters': {}}}]
        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            message = self.provider.chat(
                DEFAULT_KODEX_MODEL,
                [{'role': 'user', 'content': 'hi'}],
                tools,
                temperature=0.1,
            )
        body = captured['body']
        self.assertEqual(body['model'], DEFAULT_KODEX_MODEL)
        self.assertEqual(body['messages'], [{'role': 'user', 'content': 'hi'}])
        self.assertEqual(body['tools'], tools)
        self.assertEqual(body['temperature'], 0.1)
        self.assertFalse(body['stream'])
        self.assertNotIn('think', body)
        self.assertNotIn('options', body)
        self.assertEqual(message['content'], 'ok')
        self.assertEqual(message['_stats']['total_tokens'], 3)

    def test_normalizes_tool_calls_with_string_and_dict_arguments(self):
        reply = {
            'choices': [{
                'message': {
                    'role': 'assistant',
                    'content': None,
                    'tool_calls': [
                        {
                            'id': 'call_a',
                            'type': 'function',
                            'function': {'name': 'read_file', 'arguments': '{"path":"a.py"}'},
                        },
                        {
                            'id': 'call_b',
                            'type': 'function',
                            'function': {'name': 'list_dir', 'arguments': {'path': '.'}},
                        },
                    ],
                },
            }],
        }
        message = self.provider.parse_chat_reply(reply)
        self.assertEqual(message['tool_calls'][0]['function']['arguments'], {'path': 'a.py'})
        self.assertEqual(message['tool_calls'][1]['function']['arguments'], {'path': '.'})
        self.assertEqual(message['tool_calls'][0]['id'], 'call_a')

    def test_malformed_tool_arguments_raise(self):
        reply = {
            'choices': [{
                'message': {
                    'role': 'assistant',
                    'content': None,
                    'tool_calls': [{
                        'id': 'call_a',
                        'function': {'name': 'read_file', 'arguments': '{"path":'},
                    }],
                },
            }],
        }
        with self.assertRaises(ProviderError) as ctx:
            self.provider.parse_chat_reply(reply)
        self.assertIn('not valid JSON', str(ctx.exception))

    def test_non_object_tool_arguments_raise(self):
        reply = {
            'choices': [{
                'message': {
                    'role': 'assistant',
                    'content': None,
                    'tool_calls': [{
                        'id': 'call_a',
                        'function': {'name': 'read_file', 'arguments': '["path"]'},
                    }],
                },
            }],
        }
        with self.assertRaises(ProviderError) as ctx:
            self.provider.parse_chat_reply(reply)
        self.assertIn('JSON object', str(ctx.exception))

    def test_normalize_messages_assigns_ids_and_maps_tool_results(self):
        history = [
            {'role': 'user', 'content': 'go'},
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {'function': {'name': 'read_file', 'arguments': {'path': 'a.py'}}},
                    {'function': {'name': 'read_file', 'arguments': {'path': 'b.py'}}},
                ],
            },
            {'role': 'tool', 'tool_name': 'read_file', 'content': '{"path":"a.py"}'},
            {'role': 'tool', 'tool_name': 'read_file', 'content': '{"path":"b.py"}'},
        ]
        normalized = self.provider.normalize_messages(history)
        self.assertEqual(normalized[1]['tool_calls'][0]['id'], 'call_0')
        self.assertEqual(normalized[1]['tool_calls'][1]['id'], 'call_1')
        self.assertEqual(normalized[1]['tool_calls'][0]['function']['arguments'], '{"path":"a.py"}')
        self.assertEqual(normalized[2], {
            'role': 'tool',
            'tool_call_id': 'call_0',
            'content': '{"path":"a.py"}',
        })
        self.assertEqual(normalized[3]['tool_call_id'], 'call_1')

    def test_normalize_messages_preserves_existing_ids(self):
        history = [
            {
                'role': 'assistant',
                'content': '',
                'tool_calls': [{
                    'id': 'call_existing',
                    'function': {'name': 'list_dir', 'arguments': '{}'},
                }],
            },
            {'role': 'tool', 'tool_name': 'list_dir', 'content': '{}'},
        ]
        normalized = self.provider.normalize_messages(history)
        self.assertEqual(normalized[0]['tool_calls'][0]['id'], 'call_existing')
        self.assertEqual(normalized[1]['tool_call_id'], 'call_existing')

    def test_generated_ids_skip_ids_already_in_history(self):
        history = [
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {'function': {'name': 'read_file', 'arguments': {}}},
                    {'id': 'call_0', 'function': {'name': 'list_dir', 'arguments': {}}},
                ],
            },
            {'role': 'tool', 'tool_name': 'read_file', 'content': '{}'},
            {'role': 'tool', 'tool_name': 'list_dir', 'content': '{}'},
        ]
        normalized = self.provider.normalize_messages(history)
        ids = [call['id'] for call in normalized[0]['tool_calls']]
        self.assertEqual(ids, ['call_1', 'call_0'])
        self.assertEqual(len(set(ids)), 2)

    def test_normalize_messages_rejects_duplicate_ids(self):
        history = [
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {'id': 'call_a', 'function': {'name': 'read_file', 'arguments': {}}},
                    {'id': 'call_a', 'function': {'name': 'list_dir', 'arguments': {}}},
                ],
            },
        ]
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages(history)
        self.assertIn('Duplicate tool call id', str(ctx.exception))

    def test_normalize_messages_rejects_empty_function_name(self):
        history = [{
            'role': 'assistant',
            'content': None,
            'tool_calls': [{'function': {'name': '  ', 'arguments': {}}}],
        }]
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages(history)
        self.assertIn('function name', str(ctx.exception))

    def test_normalize_messages_rejects_missing_tool_name(self):
        history = [
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [{'function': {'name': 'read_file', 'arguments': {}}}],
            },
            {'role': 'tool', 'content': '{}'},
        ]
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages(history)
        self.assertIn('tool_name', str(ctx.exception))

    def test_normalize_messages_rejects_name_mismatch(self):
        history = [
            {
                'role': 'assistant',
                'content': None,
                'tool_calls': [{'function': {'name': 'read_file', 'arguments': {}}}],
            },
            {'role': 'tool', 'tool_name': 'list_dir', 'content': '{}'},
        ]
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages(history)
        self.assertIn('does not match', str(ctx.exception))

    def test_normalize_messages_rejects_orphan_tool_result(self):
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages([
                {'role': 'tool', 'tool_name': 'read_file', 'content': '{}'},
            ])
        self.assertIn('no matching pending', str(ctx.exception))

    def test_normalize_messages_rejects_missing_tool_results(self):
        with self.assertRaises(ProviderError) as ctx:
            self.provider.normalize_messages([{
                'role': 'assistant',
                'content': None,
                'tool_calls': [{'function': {'name': 'read_file', 'arguments': {}}}],
            }])
        self.assertIn('missing results', str(ctx.exception))

    def test_network_error_becomes_provider_error(self):
        with patch('urllib.request.urlopen', side_effect=urllib.error.URLError('refused')):
            with self.assertRaises(ProviderError) as ctx:
                self.provider.chat(DEFAULT_KODEX_MODEL, [], [])
        self.assertIn('Cannot reach', str(ctx.exception))
        self.assertIn('9931/v1', str(ctx.exception))

    def test_parse_missing_choices_raises(self):
        with self.assertRaises(ProviderError):
            self.provider.parse_chat_reply({'choices': []})

    def test_non_object_json_response_becomes_provider_error(self):
        def fake_urlopen(request, timeout=None):
            del request, timeout
            return FakeHTTPResponse(['not', 'an', 'object'])

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            with self.assertRaises(ProviderError) as ctx:
                self.provider.models()
        self.assertIn('not an object', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
