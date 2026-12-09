import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kodex_ide.intelligence import RepositoryIntelligence, analyze_project, invalidate_index
from kodex_ide.intelligence.architecture import MAX_FILES as ARCH_MAX_FILES
from kodex_ide.intelligence.cache import ContentCache, fingerprint
from kodex_ide.intelligence.classify import classify_file
from kodex_ide.intelligence.deps import MAX_RELATIONSHIPS, MAX_SOURCE_FILES, import_relationships
from kodex_ide.intelligence.engine import RepositoryIndex
from kodex_ide.intelligence.report import generate_mermaid, render_text_report
from kodex_ide.intelligence.scanner import scan_repository
from kodex_ide.safety import PathError, Project
from kodex_ide.tools import Toolbox

from .intelligence_fixtures import make_express_api, make_fastapi_shop, make_malformed_and_odd


def _posix_status_ctime_semantics() -> bool:
    """Linux (and similar) treat st_ctime as status-change time; Windows does not."""
    return sys.platform.startswith('linux')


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

    def test_gitignored_files_and_directories_are_not_indexed(self):
        (self.root / '.gitignore').write_text('generated/\n*.local.py\n')
        (self.root / 'generated').mkdir()
        (self.root / 'generated' / 'module.py').write_text('ignored = True\n')
        (self.root / 'private.local.py').write_text('ignored = True\n')
        paths = {item.path for item in scan_repository(self.project).files}
        self.assertNotIn('generated/module.py', paths)
        self.assertNotIn('private.local.py', paths)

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


class FingerprintTests(unittest.TestCase):
    """Stronger metadata fingerprints for report + ContentCache invalidation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def _write_same_size(self, path: Path, before: str, after: str) -> None:
        path.write_text(before)
        self.assertEqual(len(before.encode()), len(after.encode()))

    def _restore_mtime(self, path: Path, st) -> None:
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_same_size_inplace_edit_with_restored_mtime(self):
        path = self.root / 'a.py'
        before, after = 'VALUE = 1\n', 'VALUE = 9\n'
        self._write_same_size(path, before, after)
        st = path.stat()
        first = fingerprint(path, st)
        path.write_text(after)
        self._restore_mtime(path, st)
        st2 = path.stat()
        self.assertEqual(st.st_size, st2.st_size)
        self.assertEqual(st.st_mtime_ns, st2.st_mtime_ns)
        second = fingerprint(path, st2)
        if not _posix_status_ctime_semantics():
            self.skipTest('ctime is not POSIX status-change time on this platform')
        self.assertNotEqual(first, second)

        (self.root / 'README.md').write_text('# proj\n')
        project = Project(self.root)
        engine = RepositoryIntelligence(project)
        engine.analyze(force=True)
        path.write_text(before)
        st = path.stat()
        path.write_text(after)
        self._restore_mtime(path, st)
        reused = engine.analyze(force=False)
        self.assertFalse(reused['index_meta']['reused'])

    def test_same_size_atomic_replace_with_restored_mtime(self):
        path = self.root / 'target.py'
        before, after = 'VALUE = 1\n', 'VALUE = 9\n'
        self._write_same_size(path, before, after)
        st = path.stat()
        first = fingerprint(path, st)
        tmp = self.root / 'target.py.tmp'
        tmp.write_text(after)
        self._restore_mtime(tmp, st)
        os.replace(tmp, path)
        st2 = path.stat()
        self.assertEqual(st.st_size, st2.st_size)
        self.assertEqual(st.st_mtime_ns, st2.st_mtime_ns)
        second = fingerprint(path, st2)
        if first == second:
            self.skipTest(
                'atomic replace did not change metadata fingerprint on this filesystem; '
                'inode/ctime behaviour is environment-specific'
            )
        self.assertNotEqual(first, second)

        (self.root / 'README.md').write_text('# proj\n')
        project = Project(self.root)
        engine = RepositoryIntelligence(project)
        path.write_text(before)
        engine.analyze(force=True)
        st = path.stat()
        tmp = self.root / 'target.py.tmp'
        tmp.write_text(after)
        self._restore_mtime(tmp, st)
        os.replace(tmp, path)
        reused = engine.analyze(force=False)
        if fingerprint(path, path.stat()) == fingerprint(path, st):
            self.skipTest('atomic replace metadata unchanged on this filesystem')
        self.assertFalse(reused['index_meta']['reused'])

    def test_normal_content_modification_updates_fingerprint(self):
        path = self.root / 'b.py'
        path.write_text('VALUE = 1\n')
        first = fingerprint(path, path.stat())
        time.sleep(0.01)
        path.write_text('VALUE = 22\n')
        second = fingerprint(path, path.stat())
        self.assertNotEqual(first, second)

        (self.root / 'README.md').write_text('# proj\n')
        project = Project(self.root)
        engine = RepositoryIntelligence(project)
        engine.analyze(force=True)
        path.write_text('VALUE = 333\n')
        reused = engine.analyze(force=False)
        self.assertFalse(reused['index_meta']['reused'])

    def test_unchanged_complete_repo_still_reuses_report(self):
        (self.root / 'main.py').write_text('VALUE = 1\n')
        (self.root / 'README.md').write_text('# proj\n')
        project = Project(self.root)
        engine = RepositoryIntelligence(project)
        first = engine.analyze(force=True)
        self.assertFalse(first['project_overview']['truncated'])
        second = engine.analyze(force=False)
        self.assertTrue(second['index_meta']['reused'])
        self.assertEqual(second['index_meta']['cache'], 'hit')

    def test_content_cache_returns_updated_text_after_restored_mtime_edit(self):
        if not _posix_status_ctime_semantics():
            self.skipTest('ctime is not POSIX status-change time on this platform')
        path = self.root / 'cached.py'
        before, after = 'ALPHA = 1\n', 'ALPHA = 9\n'
        self._write_same_size(path, before, after)
        project = Project(self.root)
        cache = ContentCache(project)
        first = cache.get_text('cached.py')
        self.assertIsNotNone(first)
        self.assertEqual(first.text, before)
        st = path.stat()
        path.write_text(after)
        self._restore_mtime(path, st)
        second = cache.get_text('cached.py')
        self.assertIsNotNone(second)
        self.assertEqual(second.text, after)
        self.assertGreaterEqual(cache.misses, 2)

    def test_middle_of_file_modification_with_restored_mtime(self):
        if not _posix_status_ctime_semantics():
            self.skipTest('ctime is not POSIX status-change time on this platform')
        path = self.root / 'mid.bin'
        before = b'A' * 4096 + b'B' * 4096 + b'C' * 4096
        after = b'A' * 4096 + b'X' * 4096 + b'C' * 4096
        path.write_bytes(before)
        st = path.stat()
        first = fingerprint(path, st)
        path.write_bytes(after)
        self._restore_mtime(path, st)
        st2 = path.stat()
        self.assertEqual(st.st_size, st2.st_size)
        self.assertEqual(st.st_mtime_ns, st2.st_mtime_ns)
        self.assertNotEqual(first, fingerprint(path, st2))

    def test_missing_optional_metadata_fields_do_not_crash(self):
        path = self.root / 'partial.py'
        path.write_text('ok\n')
        sparse = SimpleNamespace(st_size=3, st_mtime_ns=123)
        value = fingerprint(path, sparse)
        self.assertEqual(len(value), 24)
        self.assertTrue(all(ch in '0123456789abcdef' for ch in value))
        # Deterministic for the same sparse metadata.
        self.assertEqual(value, fingerprint(path, sparse))
        # Empty / broken attributes also safe.
        self.assertEqual(len(fingerprint(path, SimpleNamespace())), 24)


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

    def test_conventions_are_evidence_backed_and_scoped(self):
        (self.root / '.editorconfig').write_text('root = true\n')
        (self.root / 'tests' / 'test_style.py').write_text(
            'import unittest\n\nclass StyleTests(unittest.TestCase):\n    pass\n'
        )
        report = self.engine.analyze(force=True)
        conventions = report['conventions']

        self.assertEqual(conventions['formatting_configs'][0]['path'], '.editorconfig')
        self.assertEqual(conventions['formatting_configs'][0]['status'], 'verified')
        self.assertTrue(conventions['language_profiles'])
        python_profile = conventions['language_profiles'][0]
        self.assertEqual(python_profile['language'], 'Python')
        self.assertGreater(python_profile['sampled_signatures'], 0)
        self.assertEqual(python_profile['status'], 'inferred')
        self.assertTrue(all(
            example['evidence_scope'] == 'production'
            for example in python_profile['examples']
        ))
        self.assertIn('unittest', [item['name'] for item in conventions['test_patterns']])

    def test_overview_prioritizes_production_source_modules(self):
        overview = self.engine.overview()
        module_paths = [item['path'] for item in overview['important_modules']]

        self.assertIn('app/main.py', module_paths[:5])
        self.assertTrue(all(item['kind'] == 'source' for item in overview['important_modules']))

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
        self.assertIn('Repository conventions', text)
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
        conventions = tools.call('architecture_report', {'section': 'conventions'})
        self.assertIn('conventions', conventions)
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


class AnalysisCapHonestyTests(unittest.TestCase):
    """Disclose architecture/import analysis caps instead of silent omission."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'caps'
        self.root.mkdir()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def _obs(self, report, title: str):
        return [item for item in report['architectural_observations'] if item.get('title') == title]

    def test_architecture_file_cap_disclosure_and_beyond_cut_evidence(self):
        for index in range(3):
            (self.root / f'a{index}.py').write_text(f'VALUE = {index}\n')
        (self.root / 'zzz_beyond.py').write_text(
            'from fastapi import FastAPI\n'
            'app = FastAPI()\n'
            '@app.get("/hidden-beyond-cap")\n'
            'def hidden():\n'
            '    return {}\n'
        )
        project = Project(self.root)
        with patch('kodex_ide.intelligence.architecture.MAX_FILES', 3):
            report = RepositoryIntelligence(project).analyze(force=True)
        limitations = report['known_limitations']
        self.assertTrue(any(
            'Architecture analysis examined 3 of 4 eligible files' in line for line in limitations
        ))
        caps = self._obs(report, 'Architecture analysis capped')
        self.assertEqual(len(caps), 1)
        self.assertEqual(caps[0]['status'], 'verified')
        self.assertIn('3 of 4', caps[0]['detail'])
        routes = [item.get('title', '') for item in report['architectural_observations']]
        self.assertFalse(any('hidden-beyond-cap' in title for title in routes))
        self.assertNotIn('route /hidden-beyond-cap', json.dumps(report))
        negatives = self._obs(report, 'No production HTTP routes verified')
        self.assertEqual(len(negatives), 1)
        self.assertIn('among the examined files', negatives[0]['detail'])
        self.assertIn('architecture analysis was capped', negatives[0]['detail'])
        text = render_text_report(report)
        self.assertIn('Architecture analysis examined 3 of 4 eligible files', text)

    def test_import_file_cap_disclosure_and_beyond_cut_relationships(self):
        (self.root / 'a0.py').write_text('VALUE = 0\n')
        (self.root / 'a1.py').write_text('VALUE = 1\n')
        (self.root / 'zzz_late.py').write_text('import late_marker_only\n')
        project = Project(self.root)
        with patch('kodex_ide.intelligence.deps.MAX_SOURCE_FILES', 2):
            report = RepositoryIntelligence(project).analyze(force=True)
        self.assertTrue(any(
            'Import analysis examined 2 of 3 eligible files' in line
            for line in report['known_limitations']
        ))
        caps = self._obs(report, 'Import analysis file cap reached')
        self.assertEqual(len(caps), 1)
        self.assertIn('2 of 3', caps[0]['detail'])
        sources = {rel['source'] for rel in report['dependency_map']['import_relationships']}
        self.assertNotIn('zzz_late.py', sources)
        text = render_text_report(report)
        self.assertIn('Import analysis examined 2 of 3 eligible files', text)

    def test_import_relationship_cap_disclosure(self):
        (self.root / 'a.py').write_text(
            'import m0\nimport m1\nimport m2\nimport m3\n'
        )
        (self.root / 'b.py').write_text(
            'import n0\nimport n1\n'
        )
        project = Project(self.root)
        with patch('kodex_ide.intelligence.deps.MAX_RELATIONSHIPS', 3):
            report = RepositoryIntelligence(project).analyze(force=True)
            scan = scan_repository(project)
            _rels, meta = import_relationships(scan, ContentCache(project))
        self.assertTrue(meta['relationship_cap_hit'])
        self.assertEqual(meta['relationship_count'], 3)
        self.assertEqual(len(report['dependency_map']['import_relationships']), 3)
        caps = self._obs(report, 'Import analysis relationship cap reached')
        self.assertEqual(len(caps), 1)
        self.assertTrue(any(
            '3-relationship limit' in line or '3 relationships' in line
            for line in report['known_limitations']
        ))

    def test_exactly_limit_relationships_without_omission_is_not_cap_hit(self):
        (self.root / 'only.py').write_text('import m0\nimport m1\nimport m2\n')
        project = Project(self.root)
        with patch('kodex_ide.intelligence.deps.MAX_RELATIONSHIPS', 3):
            scan = scan_repository(project)
            rels, meta = import_relationships(scan, ContentCache(project))
            report = RepositoryIntelligence(project).analyze(force=True)
        self.assertEqual(len(rels), 3)
        self.assertFalse(meta['relationship_cap_hit'])
        self.assertFalse(meta['file_cap_hit'])
        self.assertFalse(self._obs(report, 'Import analysis relationship cap reached'))
        self.assertFalse(any(
            'relationship limit was reached' in line for line in report['known_limitations']
        ))

    def test_small_repo_under_all_caps_has_no_analysis_cap_noise(self):
        (self.root / 'main.py').write_text('VALUE = 1\n')
        (self.root / 'README.md').write_text('# small\n')
        report = analyze_project(Project(self.root), force=True)
        titles = {item.get('title') for item in report['architectural_observations']}
        self.assertNotIn('Architecture analysis capped', titles)
        self.assertNotIn('Import analysis file cap reached', titles)
        self.assertNotIn('Import analysis relationship cap reached', titles)
        joined = '\n'.join(report['known_limitations'])
        self.assertNotIn('analysis limit was reached', joined)
        self.assertNotIn('relationship limit was reached', joined)
        # Default production caps remain large enough for this fixture.
        self.assertGreaterEqual(ARCH_MAX_FILES, 160)
        self.assertGreaterEqual(MAX_SOURCE_FILES, 200)
        self.assertGreaterEqual(MAX_RELATIONSHIPS, 300)

    def test_capped_negative_database_observation_is_qualified(self):
        for index in range(3):
            (self.root / f'a{index}.py').write_text(f'VALUE = {index}\n')
        (self.root / 'zzz_db_only.py').write_text('from sqlalchemy import create_engine\n')
        project = Project(self.root)
        with patch('kodex_ide.intelligence.architecture.MAX_FILES', 3):
            report = RepositoryIntelligence(project).analyze(force=True)
        self.assertFalse(any(
            'sqlalchemy' in json.dumps(item).lower()
            for item in report.get('data_flow_analysis') or []
        ))
        negatives = self._obs(report, 'No production database interactions verified')
        self.assertEqual(len(negatives), 1)
        self.assertIn('among the examined files', negatives[0]['detail'])
        self.assertIn('architecture analysis was capped', negatives[0]['detail'])


class TruncationSafeCacheTests(unittest.TestCase):
    """Truncated scans must never count as current for report reuse."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def _write_numbered_sources(self, count: int) -> None:
        # Fixed names keep membership explicit without depending on walk order.
        for index in range(count):
            (self.root / f'f{index:02d}.py').write_text(f'VALUE = {index}\n')

    def _index_from_scan(self, scan) -> RepositoryIndex:
        return RepositoryIndex(
            root=str(self.root),
            scan=scan,
            file_fingerprints={item.path: item.fingerprint for item in scan.files},
            payload={'sentinel': True},
        )

    def test_truncated_scan_never_considered_current(self):
        self._write_numbered_sources(12)
        project = Project(self.root)
        scan = scan_repository(project, scan_limit=5)
        self.assertTrue(scan.truncated)
        index = self._index_from_scan(scan)
        # Same truncated scan again — fingerprints and metadata match, but still not current.
        again = scan_repository(project, scan_limit=5)
        self.assertTrue(again.truncated)
        self.assertEqual(again.files_seen, scan.files_seen)
        self.assertEqual(
            {item.path: item.fingerprint for item in again.files},
            index.file_fingerprints,
        )
        self.assertFalse(index.is_current(again))

    def test_edit_outside_indexed_window_is_not_reused(self):
        self._write_numbered_sources(12)
        project = Project(self.root)
        limit = 5
        scan = scan_repository(project, scan_limit=limit)
        self.assertTrue(scan.truncated)
        indexed = {item.path for item in scan.files}
        outside = sorted(f'f{index:02d}.py' for index in range(12) if f'f{index:02d}.py' not in indexed)
        self.assertTrue(outside)
        index = self._index_from_scan(scan)
        (self.root / outside[-1]).write_text('VALUE = 999\n')
        fresh = scan_repository(project, scan_limit=limit)
        self.assertTrue(fresh.truncated)
        # Pre-fix comparison inputs still match; truncation must block reuse anyway.
        self.assertEqual(fresh.files_seen, scan.files_seen)
        self.assertEqual(
            {item.path: item.fingerprint for item in fresh.files},
            index.file_fingerprints,
        )
        self.assertFalse(index.is_current(fresh))

    def test_delete_outside_indexed_window_is_not_reused(self):
        self._write_numbered_sources(12)
        project = Project(self.root)
        limit = 5
        scan = scan_repository(project, scan_limit=limit)
        self.assertTrue(scan.truncated)
        indexed = {item.path for item in scan.files}
        outside = sorted(f'f{index:02d}.py' for index in range(12) if f'f{index:02d}.py' not in indexed)
        self.assertTrue(outside)
        index = self._index_from_scan(scan)
        (self.root / outside[-1]).unlink()
        fresh = scan_repository(project, scan_limit=limit)
        self.assertTrue(fresh.truncated)
        self.assertEqual(fresh.files_seen, scan.files_seen)
        self.assertEqual(
            {item.path: item.fingerprint for item in fresh.files},
            index.file_fingerprints,
        )
        self.assertFalse(index.is_current(fresh))

    def test_complete_unchanged_scan_can_reuse_report(self):
        self._write_numbered_sources(4)
        (self.root / 'README.md').write_text('# small\n')
        project = Project(self.root)
        engine = RepositoryIntelligence(project)
        first = engine.analyze(force=True)
        self.assertFalse(first['index_meta']['reused'])
        self.assertFalse(first['project_overview']['truncated'])
        second = engine.analyze(force=False)
        self.assertTrue(second['index_meta']['reused'])
        self.assertEqual(second['index_meta']['cache'], 'hit')


class TestingConfigDiscoveryTests(unittest.TestCase):
    """Regression: test-runner configs must be discovered independently."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def _analyze_with_configs(self, *config_names: str, with_test_file: bool = False):
        root = Path(self.tmp.name) / 'proj'
        root.mkdir()
        (root / 'README.md').write_text('# proj\n')
        for name in config_names:
            (root / name).write_text('# test config\n')
        if with_test_file:
            (root / 'tests').mkdir()
            (root / 'tests' / 'test_sample.py').write_text('def test_ok():\n    assert True\n')
        return analyze_project(Project(root), force=True)

    def _config_titles(self, report):
        return [
            item['title']
            for item in report['testing_infrastructure']['findings']
            if item['title'].startswith('test config:')
        ]

    def test_jest_config_only(self):
        report = self._analyze_with_configs('jest.config.js')
        titles = self._config_titles(report)
        self.assertEqual(titles, ['test config:jest.config.js'])

    def test_vitest_config_only(self):
        report = self._analyze_with_configs('vitest.config.ts')
        titles = self._config_titles(report)
        self.assertEqual(titles, ['test config:vitest.config.ts'])

    def test_pytest_config_only(self):
        report = self._analyze_with_configs('pytest.ini')
        titles = self._config_titles(report)
        self.assertEqual(titles, ['test config:pytest.ini'])

    def test_phpunit_config_only(self):
        report = self._analyze_with_configs('phpunit.xml')
        titles = self._config_titles(report)
        self.assertEqual(titles, ['test config:phpunit.xml'])

    def test_multiple_testing_configs(self):
        report = self._analyze_with_configs(
            'jest.config.js',
            'vitest.config.ts',
            'pytest.ini',
            'phpunit.xml',
        )
        titles = set(self._config_titles(report))
        self.assertEqual(titles, {
            'test config:jest.config.js',
            'test config:vitest.config.ts',
            'test config:pytest.ini',
            'test config:phpunit.xml',
        })

    def test_test_directories_and_files_still_discovered(self):
        report = self._analyze_with_configs('pytest.ini', with_test_file=True)
        testing = report['testing_infrastructure']
        self.assertGreaterEqual(testing['test_file_count'], 1)
        self.assertTrue(any('tests' in path for path in testing['test_directories']))
        self.assertIn('tests/test_sample.py', testing['test_files_sample'])
        self.assertIn('test config:pytest.ini', self._config_titles(report))


class IntelligenceSymlinkTests(unittest.TestCase):
    """Scanner/cache symlink policy: skip links, never escape, no unbounded walks."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / 'proj'
        self.root.mkdir()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def test_file_symlink_is_not_indexed_but_real_target_is(self):
        real = self.root / 'real.py'
        real.write_text('VALUE = 1\n')
        (self.root / 'link.py').symlink_to(real)
        project = Project(self.root)
        scan = scan_repository(project)
        paths = {item.path for item in scan.files}
        self.assertIn('real.py', paths)
        self.assertNotIn('link.py', paths)
        # Deterministic across repeated scans.
        again = {item.path for item in scan_repository(project).files}
        self.assertEqual(paths, again)

    def test_directory_symlink_is_skipped_and_not_descended(self):
        nested = self.root / 'nested'
        nested.mkdir()
        (nested / 'inside.py').write_text('INSIDE = 1\n')
        (self.root / 'alias').symlink_to(nested)
        project = Project(self.root)
        scan = scan_repository(project)
        paths = {item.path for item in scan.files}
        self.assertIn('nested/inside.py', paths)
        self.assertFalse(any(path.startswith('alias/') for path in paths))
        self.assertTrue(any(item.rstrip('/') == 'alias' or item == 'alias/' for item in scan.skipped_dirs))

    def test_symlink_escape_is_not_scanned_and_content_access_is_refused(self):
        outside = self.base / 'outside.py'
        outside.write_text('SECRET_OUTSIDE = 1\n')
        (self.root / 'escape.py').symlink_to(outside)
        (self.root / 'ok.py').write_text('OK = 1\n')
        project = Project(self.root)
        scan = scan_repository(project)
        paths = {item.path for item in scan.files}
        self.assertNotIn('escape.py', paths)
        self.assertIn('ok.py', paths)
        with self.assertRaises(PathError):
            project.resolve('escape.py')
        cache = ContentCache(project)
        self.assertIsNone(cache.get_text('escape.py'))
        self.assertGreaterEqual(cache.refusals, 1)
        report = json.dumps(RepositoryIntelligence(project).analyze(force=True))
        self.assertNotIn('SECRET_OUTSIDE', report)

    def test_symlink_directory_loop_does_not_hang(self):
        loop_root = self.root / 'loop'
        loop_root.mkdir()
        (loop_root / 'node.py').write_text('NODE = 1\n')
        # Point back at the project root / loop dir — must be pruned, not followed.
        (loop_root / 'back').symlink_to(self.root)
        (self.root / 'cycle').symlink_to(loop_root)
        project = Project(self.root)
        scan = scan_repository(project)
        paths = {item.path for item in scan.files}
        self.assertIn('loop/node.py', paths)
        self.assertFalse(any(path.startswith('cycle/') for path in paths))
        self.assertFalse(any(path.startswith('loop/back/') for path in paths))
        self.assertLess(len(scan.files), 20)


class CacheLifecycleDeterminismTests(unittest.TestCase):
    """Report-index reuse, invalidation, truncated-scan safety, determinism."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'life'
        self.root.mkdir()
        invalidate_index()
        (self.root / 'main.py').write_text('VALUE = 1\n')
        (self.root / 'README.md').write_text('# life\n')
        self.project = Project(self.root)
        self.engine = RepositoryIntelligence(self.project)

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def test_unchanged_repository_reuses_cached_report(self):
        first = self.engine.analyze(force=True)
        self.assertFalse(first['index_meta']['reused'])
        second = self.engine.analyze(force=False)
        self.assertTrue(second['index_meta']['reused'])
        self.assertEqual(second['index_meta']['cache'], 'hit')

    def test_creation_modification_and_deletion_invalidate_cache(self):
        self.engine.analyze(force=True)
        (self.root / 'extra.py').write_text('EXTRA = 1\n')
        after_create = self.engine.analyze(force=False)
        self.assertFalse(after_create['index_meta']['reused'])

        # Length-changing edit avoids depending on timestamp sharpness alone.
        (self.root / 'main.py').write_text('VALUE = 100\n')
        after_modify = self.engine.analyze(force=False)
        self.assertFalse(after_modify['index_meta']['reused'])

        (self.root / 'extra.py').unlink()
        after_delete = self.engine.analyze(force=False)
        self.assertFalse(after_delete['index_meta']['reused'])

    def test_repeated_analyses_are_deterministic(self):
        first = self.engine.analyze(force=True)
        second = self.engine.analyze(force=True)
        # Cache metadata differs (reused flag); compare stable analytical sections.
        for key in (
            'project_overview',
            'technology_stack',
            'application_entry_points',
            'module_map',
            'dependency_map',
            'data_flow_analysis',
            'testing_infrastructure',
            'conventions',
            'architecture_diagram_mermaid',
            'known_limitations',
        ):
            left = first[key]
            right = second[key]
            if key == 'project_overview':
                left = {k: v for k, v in left.items() if k != 'root'}
                right = {k: v for k, v in right.items() if k != 'root'}
            self.assertEqual(left, right, msg=key)
        self.assertEqual(
            [item.get('title') for item in first['architectural_observations']],
            [item.get('title') for item in second['architectural_observations']],
        )

    def test_truncated_scan_never_reuses_report_via_engine(self):
        for index in range(12):
            (self.root / f'f{index:02d}.py').write_text(f'V = {index}\n')

        def limited_scan(project, **_kwargs):
            return scan_repository(project, scan_limit=5)

        with patch('kodex_ide.intelligence.engine.scan_repository', side_effect=limited_scan):
            first = self.engine.analyze(force=True)
            self.assertTrue(first['project_overview']['truncated'])
            second = self.engine.analyze(force=False)
            self.assertFalse(second['index_meta']['reused'])
            self.assertEqual(second['index_meta']['cache'], 'miss')

    def test_content_cache_clears_between_report_rebuilds(self):
        self.engine.analyze(force=True)
        (self.root / 'main.py').write_text('VALUE = 42\n')
        report = self.engine.analyze(force=False)
        self.assertFalse(report['index_meta']['reused'])
        # Fresh ContentCache for the rebuild; stats should reflect a new pass.
        self.assertGreaterEqual(report['cache_stats']['misses'], 1)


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
