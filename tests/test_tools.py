import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kodex_ide.tools import Toolbox

from .fixtures import make_project


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.tools = Toolbox(make_project(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def test_overview_reads_manifests_and_hides_secrets(self):
        result = self.tools.call('project_overview', {})
        self.assertIn('README.md', result['manifests'])
        self.assertIn('package.json', result['manifests'])
        self.assertEqual(result['languages_by_file_count'].get('Python'), 1)
        names = [entry['path'] for entry in result['top_level']]
        self.assertNotIn('.env', names)
        self.assertIn('.env.example', names)

    def test_list_skips_dependency_contents(self):
        entries = self.tools.call('list_dir', {'path': '', 'depth': 2})['entries']
        node = next(e for e in entries if e['path'].startswith('node_modules'))
        self.assertEqual(node.get('contents'), 'skipped')
        self.assertFalse(any(e['path'] == 'node_modules/dep.js' for e in entries))

    def test_read_range_and_paging(self):
        result = self.tools.call('read_file', {'path': 'src/app.py', 'start': 5, 'end': 6})
        self.assertEqual([line['line'] for line in result['lines']], [5, 6])
        self.assertEqual(result['total_lines'], 6)
        self.assertIn('error', self.tools.call('read_file', {'path': 'src/app.py', 'start': 99}))

    def test_read_refuses_secret_and_escape(self):
        self.assertIn('error', self.tools.call('read_file', {'path': '.env'}))
        self.assertIn('error', self.tools.call('read_file', {'path': '../x'}))

    def test_read_refuses_large_files(self):
        (self.root / 'large.txt').write_bytes(b'x' * (1_048_577))
        self.assertIn('error', self.tools.call('read_file', {'path': 'large.txt'}))

    def test_directory_listing_handles_inaccessible_directory(self):
        with patch.object(Path, 'iterdir', side_effect=PermissionError('permission denied')):
            result = self.tools.call('list_dir', {'path': ''})
        self.assertEqual(result['entries'], [])

    def test_search_skips_dependencies_and_secrets(self):
        result = self.tools.call('search_code', {'query': 'hello'})
        paths = [match['path'] for match in result['matches']]
        self.assertIn('src/app.py', paths)
        self.assertNotIn('node_modules/dep.js', paths)
        self.assertEqual(self.tools.call('search_code', {'query': 'supersecret'})['matches'], [])

    def test_edit_requires_single_exact_match(self):
        self.assertIn('error', self.tools.call('edit_file', {'path': 'src/app.py', 'old_text': 'return', 'new_text': 'x'}))
        self.assertIn('error', self.tools.call('edit_file', {'path': 'src/app.py', 'old_text': 'nope', 'new_text': 'x'}))
        done = self.tools.call('edit_file', {'path': 'src/app.py', 'old_text': 'return "hi"', 'new_text': 'return "hello"'})
        self.assertEqual(done['edited'], 'src/app.py')
        self.assertIn('return "hello"', (self.root / 'src' / 'app.py').read_text())
        self.assertFalse(list(self.root.rglob('*.kodex-tmp')))

    def test_create_file_refuses_existing_and_escape(self):
        self.assertEqual(self.tools.call('create_file', {'path': 'src/new/mod.py', 'content': 'x = 1\n'})['created'], 'src/new/mod.py')
        self.assertIn('error', self.tools.call('create_file', {'path': 'src/app.py', 'content': 'x'}))
        self.assertIn('error', self.tools.call('create_file', {'path': '../evil.py', 'content': 'x'}))
        self.assertIn('error', self.tools.call('create_file', {'path': '.env.local', 'content': 'x'}))

    def test_checks_use_only_project_scripts(self):
        self.assertEqual(self.tools.call('run_checks', {'check': 'test'})['status'], 'passed')
        self.assertEqual(self.tools.call('run_checks', {'check': 'typecheck'})['status'], 'not_configured')
        self.assertIn('error', self.tools.call('run_checks', {'check': 'rm -rf /'}))

    def test_unknown_tool(self):
        self.assertIn('error', self.tools.call('shell', {'cmd': 'ls'}))


if __name__ == '__main__':
    unittest.main()
