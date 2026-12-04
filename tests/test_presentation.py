import unittest

from kodex_ide.highlight import tokenize
from kodex_ide.languages_more import language_for
from kodex_ide.markdown import highlighted_markup, inline_markup, parse_blocks
from kodex_ide.steps import describe_call, describe_result


def kinds(text, lang_name):
    lang = language_for(lang_name)
    return [(text[a:b], kind) for a, b, kind in tokenize(text, lang)]


class HighlightTests(unittest.TestCase):
    def test_language_lookup(self):
        self.assertEqual(language_for('src/app.py').name, 'Python')
        self.assertEqual(language_for('Makefile').name, 'Shell')
        self.assertEqual(language_for('Program.cs').name, 'C#')
        self.assertEqual(language_for('typescript').name, 'TypeScript')
        self.assertIsNone(language_for('notes.txt'))
        self.assertIsNone(language_for('LICENSE'))

    def test_language_identity_for_special_and_structured_files(self):
        expected = {
            'index.ts': 'TypeScript', 'vite.config.ts': 'TypeScript',
            'Dockerfile.dev': 'Dockerfile', '.env.local': 'Environment',
            'compose.yaml': 'YAML', 'Cargo.toml': 'TOML',
            'config.xml': 'XML', 'main.go': 'Go', 'lib.rs': 'Rust',
        }
        for path, language in expected.items():
            with self.subTest(path=path):
                self.assertEqual(language_for(path).name, language)

    def test_python_tokens(self):
        found = kinds('def add(a, b):\n    return a  # sum\n', 'x.py')
        self.assertIn(('def', 'keyword'), found)
        self.assertIn(('add', 'function'), found)
        self.assertIn(('return', 'keyword'), found)
        self.assertIn(('# sum', 'comment'), found)

    def test_keyword_inside_string_and_comment_is_not_a_keyword(self):
        found = kinds('x = "def return"  # class\n', 'x.py')
        self.assertIn(('"def return"', 'string'), found)
        self.assertNotIn(('def', 'keyword'), found)
        self.assertNotIn(('class', 'keyword'), found)

    def test_triple_quote_and_unterminated_string(self):
        found = kinds('"""doc\nstring"""\nname = "open', 'x.py')
        self.assertEqual(found[0][1], 'string')
        self.assertIn(('"open', 'string'), found)

    def test_numbers_and_types(self):
        found = kinds('int x = 0x1F + 3.5;\nclass Foo {}', 'a.cs')
        self.assertIn(('0x1F', 'number'), found)
        self.assertIn(('3.5', 'number'), found)
        self.assertIn(('Foo', 'type'), found)
        self.assertIn(('class', 'keyword'), found)

    def test_c_preprocessor_and_block_comment(self):
        found = kinds('#include <stdio.h>\n/* hi\nthere */\nint main(){}', 'a.c')
        self.assertEqual(found[0][1], 'preproc')
        self.assertIn(('/* hi\nthere */', 'comment'), found)
        self.assertIn(('main', 'function'), found)

    def test_unknown_language_and_huge_input_are_left_plain(self):
        self.assertEqual(tokenize('whatever', None), [])
        self.assertEqual(tokenize('x' * 500_000, language_for('a.py')), [])

    def test_spans_never_overlap_and_stay_in_range(self):
        text = 'a = "x" # c\nb = 12\n' * 50
        spans = tokenize(text, language_for('a.py'))
        last = 0
        for start, end, _ in spans:
            self.assertGreaterEqual(start, last)
            self.assertLessEqual(end, len(text))
            last = end


class MarkdownTests(unittest.TestCase):
    def test_blocks(self):
        blocks = parse_blocks('# Title\n\nSome **bold** text\nsecond line.\n\n- one\n- two\n\n1. first\n2) second\n\n```python\nx = 1\n```\nafter')
        self.assertEqual([b.kind for b in blocks], ['heading', 'paragraph', 'bullet', 'bullet', 'numbered', 'numbered', 'code', 'paragraph'])
        self.assertEqual(blocks[1].text, 'Some **bold** text second line.')
        self.assertEqual((blocks[6].lang, blocks[6].text), ('python', 'x = 1'))
        self.assertEqual(blocks[4].marker, '1.')

    def test_unclosed_fence_runs_to_end(self):
        blocks = parse_blocks('```js\nlet a = 1;\nlet b = 2;')
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].text, 'let a = 1;\nlet b = 2;')

    def test_inline_markup_escapes_everything(self):
        out = inline_markup('use `a<b` and **<i>hi</i>** & *it*')
        self.assertIn('a&lt;b', out)
        self.assertIn('<b>&lt;i&gt;hi&lt;/i&gt;</b>', out)
        self.assertIn('&amp;', out)
        self.assertIn('<i>it</i>', out)
        self.assertNotIn('<i>hi', out)

    def test_inline_markup_leaves_plain_text_alone(self):
        self.assertEqual(inline_markup('a * b * c and 2*3'), 'a * b * c and 2*3')


class CodeMarkupTests(unittest.TestCase):
    COLORS = {kind: '#abcdef' for kind in ('comment', 'string', 'number', 'keyword', 'type', 'function', 'builtin', 'decorator', 'preproc', 'constant')}

    def test_tokens_are_wrapped_and_plain_text_is_kept(self):
        out = highlighted_markup('def f(): return 1', language_for('x.py'), self.COLORS)
        self.assertIn('<span foreground="#abcdef">def</span>', out)
        self.assertIn(' return ' if False else 'return', out)
        self.assertTrue(out.startswith('<span'))

    def test_code_is_escaped_and_cannot_inject_markup(self):
        out = highlighted_markup('x = "<b>hi</b>" & y  # <i>', language_for('x.py'), self.COLORS)
        self.assertNotIn('<b>', out)
        self.assertNotIn('<i>', out)
        self.assertIn('&lt;b&gt;', out)
        self.assertIn('&amp;', out)

    def test_comments_are_italic_and_unknown_languages_are_plain(self):
        self.assertIn('style="italic"', highlighted_markup('# note', language_for('x.py'), self.COLORS))
        self.assertEqual(highlighted_markup('a < b', None, self.COLORS), 'a &lt; b')

    def test_text_round_trips_once_tags_are_removed(self):
        import re
        import xml.sax.saxutils as saxutils
        source = 'def add(a, b):\n    return a - b   # bug\n"s" 12\n'
        out = highlighted_markup(source, language_for('x.py'), self.COLORS)
        self.assertEqual(saxutils.unescape(re.sub(r'<[^>]+>', '', out)), source)


class StepTests(unittest.TestCase):
    def test_descriptions(self):
        self.assertEqual(describe_call('read_file', {'path': 'a.py', 'start': 1, 'end': 40}), 'Reading a.py, lines 1–40')
        self.assertEqual(describe_call('list_dir', {'path': ''}), 'Browsing the project root')
        self.assertIn('“auth”', describe_call('search_code', {'query': 'auth'}))
        self.assertEqual(describe_call('mystery_tool', {}), 'Mystery tool')

    def test_results(self):
        self.assertEqual(describe_result('search_code', {'matches': [1]}), ('1 match', False))
        self.assertEqual(describe_result('search_code', {'matches': [1, 2]}), ('2 matches', False))
        self.assertEqual(describe_result('read_file', {'error': 'nope'}), ('nope', True))
        self.assertEqual(describe_result('run_checks', {'status': 'failed'}), ('failed', True))
        self.assertEqual(describe_result('run_checks', {'status': 'passed'}), ('passed', False))


if __name__ == '__main__':
    unittest.main()
