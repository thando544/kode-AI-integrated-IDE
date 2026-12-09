import json
import unittest

from kodex_ide.code_suggestions import (
    CodeSuggestionTarget,
    generate_code_suggestion,
    surrounding_code,
)
from kodex_ide.providers import ProviderError


class FakeProvider:
    def __init__(self, content):
        self.content = content
        self.request = None

    def chat(self, model, messages, tools, context=16384, temperature=0.2):
        self.request = (model, messages, tools, context, temperature)
        return {'role': 'assistant', 'content': self.content}


class CodeSuggestionTests(unittest.TestCase):
    def setUp(self):
        self.target = CodeSuggestionTarget(
            path='src/app.py',
            language='Python',
            snapshot='def greet(name):\n    return name\n',
            selection='return name',
            surrounding_code='def greet(name):\n    return name\n',
            start_offset=21,
            end_offset=32,
            line=2,
            column=5,
            diagnostics=('2:5 warning: example',),
        )

    def test_suggestion_is_requested_without_tools_and_code_fences_are_removed(self):
        provider = FakeProvider('```python\nreturn f"Hello, {name}"\n```')

        result = generate_code_suggestion(provider, 'coder:30b', self.target, 'Greet the user')

        self.assertEqual(result, 'return f"Hello, {name}"')
        model, messages, tools, context, _temperature = provider.request
        self.assertEqual(model, 'coder:30b')
        self.assertEqual(tools, [])
        self.assertEqual(context, 8192)
        request = json.loads(messages[1]['content'])
        self.assertEqual(request['selection'], 'return name')
        self.assertEqual(request['requested_change'], 'Greet the user')

    def test_empty_provider_response_is_reported(self):
        with self.assertRaises(ProviderError):
            generate_code_suggestion(FakeProvider('  '), 'coder:30b', self.target, 'Fix it')

    def test_surrounding_code_is_bounded_and_line_aligned(self):
        source = ''.join(f'line {number}\n' for number in range(100))
        offset = source.index('line 50')

        result = surrounding_code(source, offset, offset)

        self.assertIn('line 30\n', result)
        self.assertIn('line 71\n', result)
        self.assertNotIn('line 29\n', result)
        self.assertNotIn('line 72\n', result)


if __name__ == '__main__':
    unittest.main()
