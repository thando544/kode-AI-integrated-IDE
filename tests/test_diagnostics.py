from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kodex_ide.diagnostics import diagnose_text
from kodex_ide.safety import Project


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'project'
        self.root.mkdir()
        self.project = Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_syntax_error_has_line_and_column(self):
        diagnostics = diagnose_text(self.project, 'src/app.py', 'def broken(:\n    pass\n')

        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].code, 'python.syntax')
        self.assertEqual(diagnostics[0].severity, 'error')
        self.assertEqual(diagnostics[0].line, 1)
        self.assertGreaterEqual(diagnostics[0].column, 1)

    def test_python_import_resolution_checks_stdlib_local_and_project_environment(self):
        (self.root / 'local_module.py').write_text('value = 1\n')
        site_packages = self.root / '.venv' / 'lib' / 'python3.14' / 'site-packages'
        (site_packages / 'installed_module').mkdir(parents=True)
        (site_packages / 'installed_module' / '__init__.py').write_text('raise RuntimeError("must not execute")\n')
        text = (
            'import json\n'
            'import local_module\n'
            'import installed_module\n'
            'import kodex_missing_package_123456\n'
        )

        diagnostics = diagnose_text(self.project, 'src/app.py', text)

        self.assertEqual([item.code for item in diagnostics], ['python.unresolved-import'])
        self.assertIn('kodex_missing_package_123456', diagnostics[0].message)
        self.assertEqual(diagnostics[0].line, 4)

    def test_invalid_json_toml_and_xml_are_reported(self):
        cases = [
            ('config.json', '{"key": }', 'json.syntax'),
            ('pyproject.toml', '[invalid', 'toml.syntax'),
            ('layout.xml', '<root>', 'xml.syntax'),
        ]

        for path, text, code in cases:
            with self.subTest(path=path):
                diagnostics = diagnose_text(self.project, path, text)
                self.assertEqual(len(diagnostics), 1)
                self.assertEqual(diagnostics[0].code, code)
                self.assertEqual(diagnostics[0].severity, 'error')
                self.assertGreaterEqual(diagnostics[0].line, 1)

    def test_unsupported_language_does_not_claim_success_or_failure(self):
        self.assertEqual(diagnose_text(self.project, 'src/app.ts', 'const x: = 1'), [])


if __name__ == '__main__':
    unittest.main()
