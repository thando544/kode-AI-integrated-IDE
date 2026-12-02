import json
import tempfile
import unittest
from pathlib import Path

from kodex_ide.cli import main

from .intelligence_fixtures import make_fastapi_shop


class CliAnalyzeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'shop'
        self.root.mkdir()
        make_fastapi_shop(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_analyze_json_and_text(self):
        out_json = Path(self.tmp.name) / 'report.json'
        out_text = Path(self.tmp.name) / 'report.md'
        self.assertEqual(main([str(self.root), '--analyze', '--format', 'json', '--out', str(out_json), '--force']), 0)
        data = json.loads(out_json.read_text())
        self.assertIn('technology_stack', data)
        self.assertIn('application_entry_points', data)
        self.assertEqual(main([str(self.root), '--analyze', '--format', 'text', '--out', str(out_text)]), 0)
        text = out_text.read_text()
        self.assertIn('Repository analysis', text)
        self.assertIn('mermaid', text.lower())


if __name__ == '__main__':
    unittest.main()
