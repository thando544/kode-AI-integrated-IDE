"""Regression tests for evidence scoping and false-positive prevention."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kodex_ide.intelligence import RepositoryIntelligence, analyze_project, invalidate_index
from kodex_ide.intelligence.classify import classify_file, evidence_scope, is_meta_detection_line
from kodex_ide.intelligence.report import generate_mermaid
from kodex_ide.safety import Project

from .intelligence_fixtures import make_fastapi_shop


class ScopeClassificationTests(unittest.TestCase):
    def test_scopes(self):
        self.assertEqual(evidence_scope('kodex_ide/app.py', 'source'), 'production')
        self.assertEqual(evidence_scope('kodex_ide/intelligence/entrypoints.py', 'source'), 'tooling')
        self.assertEqual(evidence_scope('tests/test_agent.py', 'test'), 'test')
        self.assertEqual(evidence_scope('tests/intelligence_fixtures.py', 'test'), 'fixture')
        self.assertEqual(evidence_scope('tests/benchmarks/comprehension_cases.md', 'documentation'), 'documentation')
        self.assertEqual(evidence_scope('README.md', 'documentation'), 'documentation')
        self.assertEqual(evidence_scope('tools/make_icons.py', 'source'), 'tooling')

    def test_markdown_is_documentation_even_under_tests(self):
        self.assertEqual(classify_file('tests/benchmarks/comprehension_cases.md'), ('documentation', 'Markdown'))

    def test_meta_detection_lines(self):
        self.assertTrue(is_meta_detection_line("_SPRING_APP = re.compile(r'@SpringBootApplication')"))
        self.assertTrue(is_meta_detection_line("re.compile(r'\\b(sqlalchemy|alembic)\\b')"))
        self.assertFalse(is_meta_detection_line('@SpringBootApplication'))
        self.assertFalse(is_meta_detection_line('from sqlalchemy import create_engine'))


class FalsePositiveRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        invalidate_index()

    def tearDown(self):
        invalidate_index()
        self.tmp.cleanup()

    def test_spring_boot_detector_pattern_is_not_an_entrypoint(self):
        (self.root / 'kodex_ide' / 'intelligence').mkdir(parents=True)
        (self.root / 'kodex_ide' / 'intelligence' / 'entrypoints.py').write_text(
            "import re\n_SPRING_APP = re.compile(r'@SpringBootApplication')\n"
        )
        (self.root / 'kodex_ide' / 'app.py').write_text('def main():\n    return 0\n')
        report = analyze_project(Project(self.root), force=True)
        titles = [item['title'] for item in report['application_entry_points']]
        self.assertNotIn('Spring Boot application', titles)
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertNotIn('Spring Boot', frameworks)

    def test_sqlalchemy_in_fixtures_and_docs_is_not_production(self):
        (self.root / 'app').mkdir()
        (self.root / 'app' / 'main.py').write_text('print("hi")\n')
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'intelligence_fixtures.py').write_text(
            'from sqlalchemy import create_engine\nengine = create_engine("sqlite://")\n'
            '@app.get("/health")\ndef health():\n    return {}\n'
        )
        (self.root / 'docs').mkdir()
        (self.root / 'README.md').write_text('We might use SQLAlchemy and Alembic someday.\n')
        (self.root / 'kodex_ide' / 'intelligence').mkdir(parents=True)
        (self.root / 'kodex_ide' / 'intelligence' / 'architecture.py').write_text(
            "import re\n_SIGNAL = re.compile(r'\\\\b(sqlalchemy|alembic)\\\\b')\n"
        )
        report = analyze_project(Project(self.root), force=True)
        prod_flow = ' '.join(item['title'] for item in report['data_flow_analysis'])
        self.assertNotIn('sqlalchemy', prod_flow.lower())
        non_prod = report.get('data_flow_non_production') or []
        self.assertTrue(any('sqlalchemy' in item['title'].lower() for item in non_prod))
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertNotIn('SQLAlchemy', frameworks)

    def test_fixture_routes_are_separated_from_production(self):
        make_fastapi_shop(self.root)
        report = analyze_project(Project(self.root), force=True)
        # Production routes from the shop fixture project itself are expected.
        prod_titles = [item['title'] for item in report.get('architectural_observations', []) if item.get('category') == 'route']
        self.assertTrue(any('/health' in title for title in prod_titles))

        # Now analyse a host project that only mentions routes inside a fixture file.
        host = Path(self.tmp.name) / 'host'
        host.mkdir()
        (host / 'app.py').write_text('def main():\n    return 0\n\nif __name__ == "__main__":\n    main()\n')
        (host / 'tests').mkdir()
        (host / 'tests' / 'intelligence_fixtures.py').write_text(
            '@app.get("/health")\ndef health():\n    return {"ok": True}\n'
            '@app.post("/orders")\ndef create_order():\n    return {}\n'
        )
        invalidate_index()
        host_report = analyze_project(Project(host), force=True)
        prod_route_titles = [
            item['title'] for item in host_report.get('architectural_observations', [])
            if item.get('category') == 'route' and item.get('evidence_scope') == 'production'
        ]
        self.assertFalse(any('/health' in title or '/orders' in title for title in prod_route_titles))
        non_prod = host_report.get('routes_non_production') or []
        self.assertTrue(any('/health' in item['title'] for item in non_prod))
        self.assertTrue(all(item.get('evidence_scope') in {'test', 'fixture'} for item in non_prod))

    def test_documentation_tech_mentions_are_not_stack(self):
        (self.root / 'main.py').write_text('print("x")\n')
        (self.root / 'README.md').write_text('This project does not use Express or FastAPI.\n')
        report = analyze_project(Project(self.root), force=True)
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertEqual(frameworks, [])

    def test_desktop_startup_path_discovery(self):
        (self.root / 'run.sh').write_text(
            '#!/usr/bin/env bash\ncd "$(dirname "$0")" && exec python3 -m kodex_ide "$@"\n'
        )
        (self.root / 'kodex_ide').mkdir()
        (self.root / 'kodex_ide' / '__init__.py').write_text('__version__ = "0.1.0"\n')
        (self.root / 'kodex_ide' / '__main__.py').write_text('from .app import main\n\nraise SystemExit(main())\n')
        (self.root / 'kodex_ide' / 'app.py').write_text('def main():\n    return 0\n')
        report = analyze_project(Project(self.root), force=True)
        entry_paths = {
            (item.get('evidence') or [{}])[0].get('path')
            for item in report['application_entry_points']
        }
        self.assertIn('run.sh', entry_paths)
        self.assertIn('kodex_ide/__main__.py', entry_paths)
        startup = report.get('startup_relationships') or []
        pairs = {(item['source'], item['target'], item['kind']) for item in startup}
        self.assertTrue(any(src == 'run.sh' and 'kodex_ide' in tgt for src, tgt, _kind in pairs))
        self.assertIn(('kodex_ide/__main__.py', 'kodex_ide/app.py', 'imports'), pairs)

    def test_mermaid_does_not_invent_cross_scope_edges(self):
        mermaid = generate_mermaid(
            entrypoints=[{
                'title': 'npm script:dev',
                'status': 'verified',
                'evidence_scope': 'production',
                'evidence': [{'path': 'frontend/monaco/package.json'}],
            }],
            routes=[{
                'title': 'route /health',
                'status': 'verified',
                'evidence_scope': 'fixture',
                'evidence': [{'path': 'tests/intelligence_fixtures.py', 'start_line': 1}],
            }],
            components=[],
            relationships=[],
        )
        self.assertIn('Entry: npm script:dev', mermaid)
        self.assertNotIn('route /health', mermaid)
        # No invented edge from vite entry to fixture route.
        self.assertNotIn('-->', mermaid)
        self.assertIn('without invented edges', mermaid)

    def test_mermaid_keeps_only_discovered_edges(self):
        mermaid = generate_mermaid(
            entrypoints=[{
                'title': 'Shell launches python -m kodex_ide',
                'status': 'verified',
                'evidence_scope': 'production',
                'evidence': [{'path': 'run.sh'}],
            }],
            routes=[],
            components=[],
            relationships=[{
                'source': 'run.sh',
                'target': 'kodex_ide/__main__.py',
                'kind': 'launches',
                'status': 'verified',
                'evidence_scope': 'production',
            }],
        )
        self.assertIn('run.sh', mermaid)
        self.assertIn('kodex_ide/__main__.py', mermaid)
        self.assertIn('-->', mermaid)


class KodexSelfAnalysisSmokeTests(unittest.TestCase):
    """Analyse the real KODEX tree when available (this repository)."""

    def test_kodex_repo_acceptance(self):
        root = Path(__file__).resolve().parents[1]
        if not (root / 'kodex_ide' / 'app.py').is_file():
            self.skipTest('not running inside the KODEX repository')
        invalidate_index()
        report = RepositoryIntelligence(Project(root)).analyze(force=True)
        frameworks = [item['title'] for item in report['technology_stack']['frameworks']]
        self.assertNotIn('Spring Boot', frameworks)
        self.assertNotIn('SQLAlchemy', frameworks)
        self.assertNotIn('Alembic', frameworks)
        entry_titles = [item['title'] for item in report['application_entry_points']]
        self.assertFalse(any('Spring Boot' in title for title in entry_titles))
        entry_paths = {
            (item.get('evidence') or [{}])[0].get('path')
            for item in report['application_entry_points']
        }
        self.assertTrue({'run.sh', 'kodex_ide/__main__.py'} & entry_paths)
        prod_routes = [
            item for item in report.get('architectural_observations', [])
            if item.get('category') == 'route' and item.get('evidence_scope') == 'production'
        ]
        self.assertFalse(any(
            (item.get('evidence') or [{}])[0].get('path', '').startswith('tests/')
            for item in prod_routes
        ))
        non_prod_routes = report.get('routes_non_production') or []
        self.assertTrue(any(
            (item.get('evidence') or [{}])[0].get('path', '').startswith('tests/')
            for item in non_prod_routes
        ))
        mermaid = report['architecture_diagram_mermaid']
        self.assertNotIn('route /health', mermaid)
        self.assertNotIn('route /orders', mermaid)
        startup = report.get('startup_relationships') or []
        self.assertTrue(any(item['source'] == 'run.sh' for item in startup))
        self.assertTrue(any(item['target'] == 'kodex_ide/app.py' for item in startup))


if __name__ == '__main__':
    unittest.main()
