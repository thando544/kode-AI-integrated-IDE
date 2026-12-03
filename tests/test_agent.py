import json
import tempfile
import unittest
from pathlib import Path

from kodex_ide.agent import MAX_TOOL_RESULT_CHARS, Agent
from kodex_ide.providers import ProviderError
from kodex_ide.tools import Toolbox

from .fixtures import make_project


class ScriptedClient:
    """Stands in for the model: replays prepared messages."""

    def __init__(self, replies):
        self.replies = list(replies)

    def chat(self, model, messages, tools, context=0, temperature=0.2):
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
        results = [e.data['result'] for e in self.events if e.kind == 'tool_result']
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

    def test_announced_action_without_tool_call_is_nudged_once_then_acts(self):
        agent = self.agent([
            {'tool_calls': [call('read_file', path='src/app.py')]},
            {'content': 'I will fix this by changing the return. Let me make that change.'},
            {'tool_calls': [EDIT]},
            {'content': 'Fixed.'},
        ])
        agent.run('change it')
        self.assertIn('return "hello"', self.target.read_text())
        self.assertEqual([e.kind for e in self.events].count('nudge'), 1)

    def test_nudges_are_bounded(self):
        agent = self.agent([{'content': "Let me do that now."}] * 6)
        agent.run('change it')
        self.assertEqual([e.kind for e in self.events].count('nudge'), 2)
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
        event = next(e for e in self.events if e.kind == 'tool_result')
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
        event = next(e for e in self.events if e.kind == 'tool_result')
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
        event = next(e for e in self.events if e.kind == 'tool_result')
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


if __name__ == '__main__':
    unittest.main()
