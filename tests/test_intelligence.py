import json
import tempfile
import unittest
from pathlib import Path

from kodex_ide.intelligence import RepositoryIntelligence, analyze_project, invalidate_index
from kodex_ide.intelligence.cache import ContentCache
from kodex_ide.intelligence.classify import classify_file
from kodex_ide.intelligence.report import generate_mermaid, render_text_report
from kodex_ide.intelligence.scanner import scan_repository
from kodex_ide.safety import Project
from kodex_ide.tools import Toolbox

from .intelligence_fixtures import make_express_api, make_fastapi_shop, make_malformed_and_odd


class ClassifyTests(unittest.TestCase):
    def test_languages_and_kinds(self):
        self.assertEqual(classify_file('app/main.py'), ('source', 'Python'))
        self.assertEqual(classify_file('tests/test_main.py'), ('test', 'Python'))
        self.assertEqual(classify_file('package.json'), ('manifest', 'JSON'))
        self.assertEqual(classify_file('alembic/versions/0001.py'), ('migration', 'Python'))
        self.assertEqual(classify_file('README.md'), ('documentation', 'Markdown'))
        self.assertEqual(classify_file('Dockerfile'), ('build', 'Dockerfile'))
        self.assertEqual(classify_file('pytest.ini'), ('config', None))
        self.assertEqual(classify_file('logo.png', is_binary_hint=True), ('asset', None))
        self.assertEqual(classify_file('.env', is_secret=True), ('secret', None))


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'shop'
        self.root.mkdir()
        self.project = make_fastapi_shop(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_excludes_skip_dirs_and_secrets(self):
        scan = scan_repository(self.project)
        paths = {item.path for item in scan.files}
        self.assertIn('app/main.py', paths)
        self.assertIn('.env', paths)
        secret = next(item for item in scan.files if item.path == '.env')
        self.assertEqual(secret.kind, 'secret')
        self.assertTrue(any(item.endswith('node_modules/') or item == 'node_modules/' for item in scan.skipped_dirs))
        self.assertFalse(any(item.path.startswith('node_modules/') for item in scan.files if item.kind != 'secret'))
        self.assertFalse(any(item.path.startswith('.git/') for item in scan.files))
        self.assertGreaterEqual(scan.languages.get('Python', 0), 3)

    def test_file_size_limit_marks_large_files(self):
        big = self.root / 'blob.bin'
        big.write_bytes(b'a' * 2_000)
        scan = scan_repository(self.project, max_file_bytes=100)
        record = next(item for item in scan.files if item.path == 'blob.bin')
        self.assertEqual(record.skipped_reason, 'too_large')

    def test_scan_limit_truncation(self):
        for index in range(30):
            (self.root / f'f{index}.py').write_text('x = 1\n')
        scan = scan_repository(self.project, scan_limit=10)
        self.assertTrue(scan.truncated)
        self.assertLessEqual(len(scan.files), 10)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'shop'
        self.root.mkdir()
        self.project = make_fastapi_shop(self.root)
        self.cache = ContentCache(self.project)

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_read_prevention_and_secret_refusal(self):
        first = self.cache.get_text('app/main.py')
        second = self.cache.get_text('app/main.py')
        self.assertIsNotNone(first)
        self.assertIs(first, second)
        self.assertEqual(self.cache.hits, 1)
        self.assertIsNone(self.cache.get_text('.env'))
        self.assertGreaterEqual(self.cache.refusals, 1)

    def test_invalidation_on_change(self):
        self.cache.get_text('app/main.py')
        (self.root / 'app' / 'main.py').write_text('changed = True\n')
        again = self.cache.get_text('app/main.py')
        self.assertIn('changed', again.text)
        self.assertEqual(self.cache.misses, 2)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'shop'
        self.root.mkdir()
        invalidate_index()
        self.project = make_fastapi_shop(self.root)
        self.engine = RepositoryIntelligence(self.project)

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def test_framework_and_entrypoint_discovery(self):
        report = self.engine.analyze(force=True)
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertIn('FastAPI', frameworks)
        self.assertIn('SQLAlchemy', frameworks)
        self.assertIn('pip', report['technology_stack']['package_managers'])
        titles = [item['title'] for item in report['application_entry_points']]
        self.assertTrue(any('FastAPI' in title or '__main__' in title or 'script' in title for title in titles))
        paths = {
            (item.get('evidence') or [{}])[0].get('path')
            for item in report['application_entry_points']
        }
        self.assertIn('app/main.py', paths)

    def test_dependency_and_data_flow_evidence(self):
        report = self.engine.analyze(force=True)
        packages = [item['name'] for item in report['dependency_map']['packages']]
        self.assertIn('fastapi', packages)
        imports = report['dependency_map']['import_relationships']
        self.assertTrue(any(rel['source'] == 'app/main.py' and 'orders' in rel['target'] for rel in imports))
        self.assertTrue(report['data_flow_analysis'])
        for item in report['data_flow_analysis']:
            self.assertIn(item['status'], {'verified', 'inferred', 'unknown'})
            self.assertTrue(item.get('evidence'))

    def test_testing_and_migrations(self):
        report = self.engine.analyze(force=True)
        testing = report['testing_infrastructure']
        self.assertGreaterEqual(testing['test_file_count'], 1)
        self.assertTrue(any('tests' in path for path in testing['test_directories'] or testing['test_files_sample']))
        modules = [item['path'] for item in report['module_map']]
        self.assertTrue(any('alembic' in path for path in modules))

    def test_index_invalidation(self):
        first = self.engine.analyze(force=True)
        self.assertFalse(first['index_meta']['reused'])
        second = self.engine.analyze(force=False)
        self.assertTrue(second['index_meta']['reused'])
        (self.root / 'app' / 'extra.py').write_text('VALUE = 1\n')
        third = self.engine.analyze(force=False)
        self.assertFalse(third['index_meta']['reused'])

    def test_mermaid_and_text_report(self):
        report = self.engine.analyze(force=True)
        mermaid = report['architecture_diagram_mermaid']
        self.assertIn('flowchart', mermaid)
        text = render_text_report(report)
        self.assertIn('Technology stack', text)
        self.assertIn('Known limitations', text)
        self.assertIn('```mermaid', text)

    def test_overview_tool_and_architecture_tool_are_read_only(self):
        before = {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob('*')
            if path.is_file() and '.git' not in path.parts
        }
        tools = Toolbox(self.project)
        overview = tools.call('project_overview', {})
        self.assertIn('frameworks', overview)
        self.assertIn('entry_points', overview)
        report = tools.call('architecture_report', {'section': 'entrypoints'})
        self.assertEqual(report['section'], 'application_entry_points')
        after = {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob('*')
            if path.is_file() and '.git' not in path.parts
        }
        self.assertEqual(before, after)
        self.assertIn('error', tools.call('architecture_report', {'section': 'nope'}))

    def test_secrets_never_appear_in_report_bodies(self):
        report = json.dumps(self.engine.analyze(force=True))
        self.assertNotIn('do-not-read', report)
        self.assertNotIn('SECRET=do-not-read', report)


class ExpressAndOddProjectsTests(unittest.TestCase):
    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def test_express_stack(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / 'billing'
        root.mkdir()
        project = make_express_api(root)
        report = analyze_project(project, force=True)
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertIn('Express', frameworks)
        entry_paths = {
            (item.get('evidence') or [{}])[0].get('path')
            for item in report['application_entry_points']
        }
        self.assertTrue({'src/server.js', 'package.json'} & entry_paths)
        self.assertGreaterEqual(report['testing_infrastructure']['test_file_count'], 1)

    def test_malformed_manifests_do_not_crash(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / 'odd'
        root.mkdir()
        project = make_malformed_and_odd(root)
        report = analyze_project(project, force=True)
        self.assertIn('project_overview', report)
        self.assertGreaterEqual(report['project_overview']['files_indexed'], 1)
        self.assertIn('flowchart', generate_mermaid(
            entrypoints=[], routes=[], components=[], relationships=[],
        ))


class LargeRepoHandlingTests(unittest.TestCase):
    def test_many_files_stay_bounded(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / 'big'
        root.mkdir()
        (root / 'README.md').write_text('# big\n')
        for index in range(250):
            folder = root / f'pkg{index % 20}'
            folder.mkdir(exist_ok=True)
            (folder / f'mod{index}.py').write_text(f'VALUE = {index}\n')
        project = Project(root)
        report = RepositoryIntelligence(project).analyze(force=True)
        self.assertGreaterEqual(report['project_overview']['files_indexed'], 100)
        self.assertIn('architecture_diagram_mermaid', report)
        self.tmp.cleanup()
        invalidate_index()


if __name__ == '__main__':
    unittest.main()
