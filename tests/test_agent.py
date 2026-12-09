import json
import tempfile
import unittest
from pathlib import Path

from kodex_ide.agent import (
    MAX_OVERVIEW_CONTEXT_CHARS,
    MAX_TOOL_RESULT_CHARS,
    Agent,
    _overview_context,
    compact_messages,
    _request_tokens,
)
from kodex_ide.providers import ProviderError
from kodex_ide.tools import Toolbox

from .fixtures import make_project


class ScriptedClient:
    """Stands in for the model: replays prepared messages."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def chat(self, model, messages, tools, context=0, temperature=0.2):
        self.requests.append({'messages': messages, 'tools': tools})
        if not self.replies:
            raise ProviderError('no more scripted replies')
        reply = dict(self.replies.pop(0))
        reply.setdefault('role', 'assistant')
        return reply


def call(name, **arguments):
    return {'function': {'name': name, 'arguments': arguments}}


EDIT = call('edit_file', path='src/app.py', old_text='return "hi"', new_text='return "hello"')


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.tools = Toolbox(make_project(self.root))
        self.events = []
        self.target = self.root / 'src' / 'app.py'

    def tearDown(self):
        self.tmp.cleanup()

    def agent(self, replies, approve=lambda *_: True):
        return Agent(ScriptedClient(replies), 'test', self.tools, approve, self.events.append)

    def test_edit_before_read_is_refused(self):
        self.agent([{'tool_calls': [EDIT]}, {'content': 'ok'}]).run('change it')
        self.assertIn('return "hi"', self.target.read_text())
        results = [e.data['result'] for e in self.events if e.kind == 'tool_result' and e.text == 'edit_file']
        self.assertIn('not read', results[0]['error'])

    def test_read_then_edit_with_approval(self):
        asked = []
        agent = self.agent([
            {'tool_calls': [call('project_overview')]},
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'done'},
        ], approve=lambda name, args, preview: asked.append((name, preview)) or True)
        agent.run('change greeting')
        self.assertIn('return "hello"', self.target.read_text())
        self.assertEqual(asked[0][0], 'edit_file')
        self.assertIn('-    return "hi"', asked[0][1])
        self.assertEqual(self.events[-1].kind, 'done')

    def test_declined_edit_changes_nothing(self):
        agent = self.agent([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'ok'},
        ], approve=lambda *_: False)
        agent.run('change it')
        self.assertIn('return "hi"', self.target.read_text())
        self.assertTrue(any(e.kind == 'declined' for e in self.events))

    def test_announced_action_without_tool_call_finishes_without_retry(self):
        agent = self.agent([
            {'content': 'I will fix this by changing the return. Let me make that change.'},
        ])
        agent.run('change it')
        self.assertIn('return "hi"', self.target.read_text())
        self.assertEqual([e.kind for e in self.events].count('nudge'), 0)
        self.assertEqual(self.events[-1].kind, 'done')

    def test_first_response_runs_project_overview_before_provider_call(self):
        client = ScriptedClient([{'content': 'This project uses Python.'}])
        agent = Agent(client, 'test', self.tools, lambda *_: True, self.events.append)
        agent.run('What is in this project?')

        self.assertEqual([event.kind for event in self.events[:2]], ['tool_call', 'tool_result'])
        self.assertEqual(self.events[0].text, 'project_overview')
        sent_user = next(message for message in client.requests[0]['messages'] if message['role'] == 'user')
        self.assertIn('Verified repository evidence from project_overview tool', sent_user['content'])
        encoded = sent_user['content'].split('Verified repository evidence from project_overview tool:\n', 1)[1]
        context = json.loads(encoded)
        self.assertIn('src/app.py', [item['path'] for item in context['important_modules']])
        self.assertIn('test', json.dumps(context['manifest_excerpts']))
        self.assertIn('testing', context)
        self.assertIn('language_profiles', context['conventions'])
        self.assertEqual(context['important_modules'][0]['path'], 'src/app.py')

    def test_agent_can_request_safe_file_diagnostics(self):
        self.target.write_text('def broken(:\n    pass\n')
        self.agent([
            {'tool_calls': [call('diagnose_file', path='src/app.py')]},
            {'content': 'The file has a syntax error.'},
        ]).run('Check this file for syntax errors.')

        result = next(
            event.data['result']
            for event in self.events
            if event.kind == 'tool_result' and event.text == 'diagnose_file'
        )
        self.assertEqual(result['diagnostics'][0]['code'], 'python.syntax')
        self.assertFalse(any(event.kind == 'error' for event in self.events))

    def test_overview_context_stays_valid_and_bounded_for_large_projects(self):
        overview = self.tools.call('project_overview', {})
        overview['top_level'] = [{'path': f'src/package_{n}/', 'kind': 'dir'} for n in range(100)]
        overview['important_modules'] = [
            {'path': f'src/package_{n}/module.py', 'kind': 'source', 'language': 'Python'}
            for n in range(100)
        ]
        overview['manifests'] = {
            'package.json': {'text': 'x' * 10_000, 'truncated': False},
            'README.md': {'text': 'y' * 10_000, 'truncated': False},
        }
        overview['conventions'] = {
            'formatting_configs': [{'path': f'config-{n}.json'} for n in range(20)],
            'architectural_patterns': [
                {'name': f'pattern-{n}', 'count': n, 'examples': [{'name': 'x' * 100}]}
                for n in range(20)
            ],
        }

        encoded = _overview_context(overview)
        context = json.loads(encoded)

        self.assertLessEqual(len(encoded), MAX_OVERVIEW_CONTEXT_CHARS)
        self.assertTrue(context['context_truncated'])
        self.assertTrue(context['important_modules'])
        self.assertTrue(context['conventions']['architectural_patterns'])
        self.assertTrue(context['manifest_excerpts'])
        self.assertTrue(context['manifest_excerpts'][0]['truncated'])

    def test_overview_runs_once_per_conversation_and_refreshes_on_a_later_turn(self):
        class CountingTools(Toolbox):
            overview_calls = 0

            def call(self, name, args):
                if name == 'project_overview':
                    self.overview_calls += 1
                return super().call(name, args)

        tools = CountingTools(self.tools.project)
        client = ScriptedClient([
            {'tool_calls': [call('project_overview')]},
            {'content': 'The overview is available.'},
            {'tool_calls': [call('project_overview')]},
        ])
        agent = Agent(client, 'test', tools, lambda *_: True, self.events.append)
        agent.run('Explain the project')
        self.assertEqual(tools.overview_calls, 1)
        agent.run('Refresh the repository overview')
        self.assertEqual(tools.overview_calls, 2)

    def test_first_request_fits_context_budget_for_provider_without_declared_limit(self):
        client = ScriptedClient([{'content': 'done'}])
        agent = Agent(client, 'test', self.tools, lambda *_: True, self.events.append, context=8192)
        agent.run('Please inspect this project. ' * 2000, ide_context='editor context ' * 2000)
        request = client.requests[0]
        self.assertLessEqual(
            _request_tokens(request['messages'], request['tools']),
            int(8192 * 0.625),
        )

    def test_small_context_keeps_the_user_task_and_respects_input_budget(self):
        client = ScriptedClient([{'content': 'done'}])
        agent = Agent(client, 'test', self.tools, lambda *_: True, self.events.append, context=4096)
        task = 'Explain the authentication flow.'
        agent.run(task, ide_context='editor context ' * 2000)
        request = client.requests[0]
        user = next(message['content'] for message in request['messages'] if message['role'] == 'user')
        self.assertIn(task, user)
        self.assertLessEqual(_request_tokens(request['messages'], request['tools']), int(4096 * 0.625))

    def test_action_announcement_does_not_trigger_extra_model_calls(self):
        client = ScriptedClient([{'content': 'Let me do that now.'}] * 6)
        agent = Agent(client, 'test', self.tools, lambda *_: True, self.events.append)
        agent.run('change it')
        self.assertEqual(len(client.replies), 5)
        self.assertEqual([e.kind for e in self.events].count('nudge'), 0)
        self.assertEqual(self.events[-1].kind, 'done')

    def test_polite_closer_is_not_nudged(self):
        self.agent([{'content': 'Fixed add() in src/app.py. Let me know if you want me to run the tests.'}]).run('x')
        self.assertNotIn('nudge', [e.kind for e in self.events])

    def test_plain_final_answer_is_not_nudged(self):
        self.agent([{'content': 'The project is a calculator. No files were changed.'}]).run('explain')
        self.assertNotIn('nudge', [e.kind for e in self.events])

    def test_edit_guard_blocks_a_file_with_unsaved_typing(self):
        asked = []
        agent = Agent(ScriptedClient([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'I could not edit it.'},
        ]), 'test', self.tools, lambda *a: asked.append(a) or True, self.events.append,
            edit_guard=lambda rel: 'You have unsaved changes in this file.' if rel == 'src/app.py' else None)
        agent.run('change it')
        self.assertIn('return "hi"', self.target.read_text())
        self.assertEqual(asked, [])  # blocked before the person is even asked
        results = [e.data['result'] for e in self.events if e.kind == 'tool_result']
        self.assertIn('unsaved', results[-1]['error'])

    def test_typing_during_the_approval_card_still_protects_the_file(self):
        state = {'typing': False}

        def approve(*_args):
            state['typing'] = True  # the person starts typing in the file while the card is open, then approves
            return True

        agent = Agent(ScriptedClient([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'done'},
        ]), 'test', self.tools, approve, self.events.append,
            edit_guard=lambda rel: 'You have unsaved changes in this file.' if state['typing'] else None)
        agent.run('change it')
        self.assertIn('return "hi"', self.target.read_text())
        results = [e.data['result'] for e in self.events if e.kind == 'tool_result']
        self.assertIn('unsaved', results[-1]['error'])

    def test_edit_guard_lets_other_files_through(self):
        agent = Agent(ScriptedClient([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'done'},
        ]), 'test', self.tools, lambda *_: True, self.events.append, edit_guard=lambda rel: None)
        agent.run('change it')
        self.assertIn('return "hello"', self.target.read_text())

    def test_step_limit(self):
        looping = [{'tool_calls': [call('list_dir')]}] * 5
        agent = Agent(ScriptedClient(looping), 'test', self.tools, lambda *_: True, self.events.append, max_steps=3)
        agent.run('loop')
        self.assertIn('Stopped after 3 steps', self.events[-1].text)

    def test_model_error_is_reported(self):
        self.agent([]).run('anything')
        self.assertEqual(self.events[-1].kind, 'error')

    def test_small_tool_result_is_stored_unchanged(self):
        agent = self.agent([
            {'tool_calls': [call('list_dir', path='')]},
            {'content': 'done'},
        ])
        agent.run('look')
        event = next(e for e in self.events if e.kind == 'tool_result' and e.text == 'list_dir')
        stored = agent.messages[-2]['content']
        self.assertEqual(agent.messages[-2]['role'], 'tool')
        self.assertEqual(stored, json.dumps(event.data['result']))
        self.assertLessEqual(len(stored), MAX_TOOL_RESULT_CHARS)
        self.assertIsNot(json.loads(stored).get('truncated'), True)

    def test_oversized_tool_result_is_valid_json_and_event_stays_complete(self):
        huge = {
            'path': 'src/app.py',
            'start': 1,
            'end': 200,
            'total_lines': 900,
            'lines': [{'line': n, 'text': 'x' * 80} for n in range(1, 201)],
        }
        self.assertGreater(len(json.dumps(huge)), MAX_TOOL_RESULT_CHARS)

        class WideRead(Toolbox):
            def call(self, name, args):
                if name == 'read_file':
                    return huge
                return super().call(name, args)

        tools = WideRead(self.tools.project)
        agent = Agent(ScriptedClient([
            {'tool_calls': [call('read_file', path='src/app.py', start=1, end=200)]},
            {'content': 'done'},
        ]), 'test', tools, lambda *_: True, self.events.append)
        agent.run('read it')
        event = next(e for e in self.events if e.kind == 'tool_result' and e.text == 'read_file')
        self.assertEqual(event.data['result'], huge)
        self.assertGreater(len(json.dumps(event.data['result'])), MAX_TOOL_RESULT_CHARS)
        stored = json.loads(agent.messages[-2]['content'])
        self.assertTrue(stored['truncated'])
        self.assertEqual(stored['tool'], 'read_file')
        self.assertEqual(stored['path'], 'src/app.py')
        self.assertEqual(stored['start'], 1)
        self.assertEqual(stored['end'], 200)
        self.assertEqual(stored['total_lines'], 900)
        self.assertIn('read_file', stored['retrieve'])
        self.assertEqual(stored['excerpt']['lines_included'], 200)
        self.assertLessEqual(len(agent.messages[-2]['content']), MAX_TOOL_RESULT_CHARS)
        self.assertIn('src/app.py', agent.read_paths)

    def test_oversized_architecture_report_keeps_section(self):
        huge = {'blob': 'y' * (MAX_TOOL_RESULT_CHARS + 50)}

        class WideReport(Toolbox):
            def call(self, name, args):
                if name == 'architecture_report':
                    return huge
                return super().call(name, args)

        tools = WideReport(self.tools.project)
        agent = Agent(ScriptedClient([
            {'tool_calls': [call('architecture_report', section='dependencies')]},
            {'content': 'done'},
        ]), 'test', tools, lambda *_: True, self.events.append)
        agent.run('architecture')
        event = next(e for e in self.events if e.kind == 'tool_result' and e.text == 'architecture_report')
        self.assertEqual(event.data['result'], huge)
        stored = json.loads(agent.messages[-2]['content'])
        self.assertTrue(stored['truncated'])
        self.assertEqual(stored['tool'], 'architecture_report')
        self.assertEqual(stored['section'], 'dependencies')
        self.assertIn('architecture_report', stored['retrieve'])
        self.assertIn('dependencies', stored['retrieve'])

    def test_truncated_read_still_allows_an_approved_edit(self):
        huge = {
            'path': 'src/app.py',
            'start': 1,
            'end': 20,
            'lines': [{'line': 1, 'text': 'z' * 80}] * 200,
        }

        class WideRead(Toolbox):
            def call(self, name, args):
                if name == 'read_file':
                    return huge
                return super().call(name, args)

        asked = []
        tools = WideRead(self.tools.project)
        agent = Agent(ScriptedClient([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'tool_calls': [EDIT]},
            {'content': 'done'},
        ]), 'test', tools, lambda name, args, preview: asked.append(name) or True, self.events.append)
        agent.run('change greeting')
        self.assertEqual(asked, ['edit_file'])
        self.assertIn('return "hello"', self.target.read_text())


    def test_compaction_preserves_system_and_latest_user_request(self):
        system = {'role': 'system', 'content': 'System instructions'}
        old_user = {'role': 'user', 'content': 'old context ' * 1000}
        latest_user = {'role': 'user', 'content': 'Fix the login bug'}

        compacted = compact_messages(
            [system, old_user, latest_user],
            [],
            1024,
        )

        self.assertEqual(compacted[0], system)
        self.assertEqual(compacted[-1], latest_user)
        self.assertNotIn(old_user, compacted)

    def test_compaction_keeps_tool_calls_and_results_together(self):
        system = {'role': 'system', 'content': 'Instructions'}
        old_user = {'role': 'user', 'content': 'Inspect the project'}
        assistant = {
            'role': 'assistant',
            'content': '',
            'tool_calls': [
                call('read_file', path='src/app.py'),
                call('list_dir', path='src'),
            ],
        }
        results = [
            {'role': 'tool', 'tool_name': 'read_file', 'content': '{"ok": true}'},
            {'role': 'tool', 'tool_name': 'list_dir', 'content': '{"files": []}'},
        ]
        latest_user = {'role': 'user', 'content': 'Now fix the bug'}

        compacted = compact_messages(
            [system, old_user, assistant, *results, latest_user],
            [],
            8192,
        )

        self.assertIn(assistant, compacted)
        self.assertIn(results[0], compacted)
        self.assertIn(results[1], compacted)
        self.assertEqual(compacted[-1], latest_user)

        assistant_index = compacted.index(assistant)
        self.assertEqual(
            compacted[assistant_index + 1:assistant_index + 3],
            results,
        )

    def test_compaction_excludes_incomplete_tool_call_groups(self):
        system = {'role': 'system', 'content': 'Instructions'}
        incomplete = {
            'role': 'assistant',
            'content': '',
            'tool_calls': [call('read_file', path='src/app.py')],
        }
        latest_user = {'role': 'user', 'content': 'Continue with the fix'}

        compacted = compact_messages(
            [system, incomplete, latest_user],
            [],
            8192,
        )

        self.assertEqual(compacted, [system, latest_user])

    def test_tool_definitions_count_towards_context_budget(self):
        system = {'role': 'system', 'content': 'Instructions'}
        old_user = {'role': 'user', 'content': 'x' * 900}
        latest_user = {'role': 'user', 'content': 'Fix the bug'}

        messages = [system, old_user, latest_user]
        large_tools = [
            {'type': 'function', 'function': {
                'name': 'large_tool',
                'description': 'x' * 1200,
            }}
        ]

        without_tools = compact_messages(messages, [], 1024)
        with_tools = compact_messages(messages, large_tools, 1024)

        self.assertIn(old_user, without_tools)
        self.assertNotIn(old_user, with_tools)
        self.assertEqual(with_tools[0], system)
        self.assertEqual(with_tools[-1], latest_user)

    def test_agent_respects_provider_context_limit(self):
        provider = ScriptedClient([])
        provider.context_limit = 8192

        agent = Agent(
            provider,
            'test',
            self.tools,
            lambda *_: True,
            self.events.append,
            context=16384,
        )

        self.assertEqual(agent.context, 8192)

        smaller_agent = Agent(
            provider,
            'test',
            self.tools,
            lambda *_: True,
            self.events.append,
            context=4096,
        )

        self.assertEqual(smaller_agent.context, 4096)


if __name__ == '__main__':
    unittest.main()
