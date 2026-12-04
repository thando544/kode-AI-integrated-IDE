from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from kodex_ide.providers.base import ProviderError
from kodex_ide.safety import Project
from kodex_ide.terminal_safety import classify_command, required_confirmations
from kodex_ide.terminal_suggestions import (
    DebouncedSuggestions, TerminalSuggestionService, _parse_suggestions,
)
from kodex_ide.command_discovery import CommandDiscovery


class FakeProvider:
    def __init__(self, content=None, fail=False):
        self.content, self.fail = content, fail
        self.calls = []

    def chat(self, model, messages, tools, context=16384, temperature=0.2):
        self.calls.append((model, messages, tools, context, temperature))
        if self.fail:
            raise ProviderError('offline')
        return {'role': 'assistant', 'content': self.content or '{"suggestions":[]}'}


class TerminalIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_package_scripts_make_targets_and_compose_services_discovered(self):
        (self.root / 'package.json').write_text(json.dumps({'scripts': {'test': 'vitest run', 'dev': 'vite'}}))
        (self.root / 'Makefile').write_text('test: ## run tests\n\tpytest\nclean:\n\trm -rf build\n')
        (self.root / 'compose.yaml').write_text('services:\n  api:\n    build: .\n  db:\n    image: postgres\n')
        inventory = CommandDiscovery(self.project).discover()
        commands = {item.command for item in inventory.commands}
        self.assertIn('npm run test', commands)
        self.assertIn('make test', commands)
        self.assertIn('docker compose -f compose.yaml up --build', commands)
        self.assertEqual(inventory.compose_services, ('api', 'db'))

    def test_discovery_handles_python_go_cargo_requirements_dockerfile_and_readme(self):
        (self.root / 'pyproject.toml').write_text('[project.scripts]\nserve = "app:main"\n')
        (self.root / 'requirements.txt').write_text('flask==3\n')
        (self.root / 'go.mod').write_text('module example\n')
        (self.root / 'Cargo.toml').write_text('[package]\nname="demo"\n')
        (self.root / 'Dockerfile').write_text('FROM python:3\n')
        (self.root / 'README.md').write_text('Run locally:\n```sh\npytest -q\n```\n')
        commands = {item.command for item in CommandDiscovery(self.project).discover().commands}
        self.assertIn('serve', commands)
        self.assertIn('python -m pip install -r requirements.txt', commands)
        self.assertIn('go test ./...', commands)
        self.assertIn('cargo test --manifest-path Cargo.toml', commands)
        self.assertIn('docker build -f Dockerfile .', commands)
        self.assertIn('pytest -q', commands)

    def test_poetry_scripts_are_available_as_project_commands(self):
        (self.root / 'pyproject.toml').write_text('[tool.poetry]\nname="demo"\n[tool.poetry.scripts]\nserve="app:main"\n')
        inventory = CommandDiscovery(self.project).discover()
        self.assertIn('serve', {item.command for item in inventory.commands})
        self.assertIn('pyproject.toml#scripts.serve', {item.source for item in inventory.commands})

    def test_provider_receives_redacted_project_and_working_directory_context_without_tools(self):
        (self.root / 'package.json').write_text('{"scripts":{"test":"vitest"}}')
        provider = FakeProvider('{"suggestions":[{"command":"npm run test","explanation":"Run tests","source":"package.json"}]}')
        service = TerminalSuggestionService(self.project, provider, 'model', rate_interval=0)
        cancel = threading.Event()
        response = service.suggest('test', str(self.root / 'src'), cancel,
                                   ('TOKEN=do-not-send npm test',))
        self.assertEqual(response.contextual[0].command, 'npm run test')
        _, messages, tools, context, _ = provider.calls[0]
        self.assertEqual(tools, [])
        self.assertLessEqual(context, 4096)
        payload = messages[1]['content']
        self.assertIn('src', payload)
        self.assertNotIn('do-not-send', payload)
        self.assertNotIn('TOKEN=do-not-send', payload)

    def test_local_matches_are_delivered_before_the_provider_request(self):
        (self.root / 'Makefile').write_text('test:\n\tpytest\n')
        order = []

        class OrderedProvider(FakeProvider):
            def chat(self, *args, **kwargs):
                order.append('provider')
                return super().chat(*args, **kwargs)

        service = TerminalSuggestionService(self.project, OrderedProvider(), 'model', rate_interval=0)
        service.suggest('make test', str(self.root), threading.Event(),
                        on_local=lambda response: order.append(('local', response.local[0].command)))
        self.assertEqual(order[0], ('local', 'make test'))
        self.assertEqual(order[1], 'provider')

    def test_serialized_project_context_is_valid_and_bounded(self):
        service = TerminalSuggestionService(self.project, FakeProvider(), 'model')

        class Inventory:
            commands = tuple(type('Command', (), {
                'command': f'run-{index}-' + ('x' * 500), 'source': 'manifest'
            })() for index in range(100))
            languages = ('Python', 'Rust')
            frameworks = ('GTK',)
            package_managers = ('pip',)
            compose_services = ('api', 'db')

        messages = service._messages('run tests', str(self.root), Inventory(), ())
        content = messages[1]['content']
        self.assertLessEqual(len(content), 9000)
        decoded = json.loads(content)
        self.assertIn('available_project_commands', decoded)

    def test_cache_minimum_input_and_rate_limit(self):
        provider = FakeProvider()
        service = TerminalSuggestionService(self.project, provider, 'model', rate_interval=10)
        cancel = threading.Event()
        service.suggest('abc', str(self.root), cancel)
        self.assertEqual(provider.calls, [])
        service.suggest('test this', str(self.root), cancel)
        service.suggest('test this', str(self.root), cancel)
        self.assertEqual(len(provider.calls), 1)
        service.suggest('different query', str(self.root), cancel)
        self.assertEqual(len(provider.calls), 1)

    def test_provider_failure_is_reported_and_local_commands_still_work(self):
        (self.root / 'Makefile').write_text('test:\n\tpytest\n')
        service = TerminalSuggestionService(self.project, FakeProvider(fail=True), 'model', rate_interval=0)
        response = service.suggest('make test', str(self.root), threading.Event())
        self.assertTrue(response.error)
        self.assertEqual(response.local[0].command, 'make test')

    def test_cancellation_avoids_starting_provider_request(self):
        provider = FakeProvider()
        service = TerminalSuggestionService(self.project, provider, 'model')
        cancel = threading.Event()
        cancel.set()
        service.suggest('run tests', str(self.root), cancel)
        self.assertEqual(provider.calls, [])

    def test_debouncer_coalesces_typing_and_discards_stale_requests(self):
        class Service:
            def __init__(self):
                self.calls = []

            def suggest(self, query, cwd, cancel):
                self.calls.append(query)
                return query

        service = Service()
        delivered = []
        debounce = DebouncedSuggestions(service, delivered.append, delay=0.03)
        debounce.request('tes', '/tmp')
        debounce.request('tests', '/tmp')
        time.sleep(0.08)
        debounce.close()
        self.assertEqual(service.calls, ['tests'])
        self.assertEqual(delivered, ['tests'])

    def test_command_safety_blocks_privilege_and_requires_high_risk_confirmation(self):
        self.assertTrue(classify_command('sudo rm -rf /tmp/x').blocked)
        self.assertTrue(classify_command("sh -c 'sudo command'").blocked)
        self.assertEqual(classify_command('rm -r temp').level, 'destructive')
        self.assertEqual(classify_command('docker compose down -v').level, 'destructive')
        production = classify_command('kubectl apply -f prod.yaml')
        self.assertEqual(production.level, 'production')
        self.assertEqual(required_confirmations(production), 2)
        self.assertEqual(required_confirmations(classify_command('rm file')), 2)
        self.assertEqual(required_confirmations(classify_command('npm test')), 1)
        self.assertEqual(required_confirmations(classify_command('sudo rm file')), 0)

    def test_generated_suggestions_reject_privilege_assignments_and_multiline_commands(self):
        content = json.dumps({'suggestions': [
            {'command': 'sudo make deploy'},
            {'command': 'TOKEN=secret npm test'},
            {'command': 'npm test\nrm -rf /'},
            {'command': 'npm test', 'explanation': 'Run tests'},
        ]})
        result = _parse_suggestions(content, ())
        self.assertEqual([item.command for item in result], ['npm test'])

    def test_terminal_execution_is_not_attached_to_suggestion_provider(self):
        # The service contract only performs a no-tools chat and returns data;
        # PTY process creation remains in TerminalPanel.start independently.
        provider = FakeProvider()
        service = TerminalSuggestionService(self.project, provider, 'model')
        service.suggest('run tests', str(self.root), threading.Event())
        self.assertEqual(provider.calls[0][2], [])
        self.assertFalse(hasattr(service, 'execute'))


if __name__ == '__main__':
    unittest.main()
