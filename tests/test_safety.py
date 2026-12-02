import os
import tempfile
import unittest
from pathlib import Path

from kodex_ide.safety import PathError, Project

from .fixtures import make_project


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.project = make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rejects_escape_and_absolute_paths(self):
        for bad in ('../x', 'src/../../x', '/etc/passwd', 'a\0b'):
            with self.assertRaises(PathError):
                self.project.resolve(bad)

    def test_rejects_symlink_escape(self):
        outside = Path(self.tmp.name) / 'outside.txt'
        outside.write_text('secret')
        os.symlink(outside, self.root / 'link.txt')
        with self.assertRaises(PathError):
            self.project.resolve('link.txt')

    def test_blocks_secrets_but_allows_templates(self):
        with self.assertRaises(PathError):
            self.project.resolve('.env')
        self.assertTrue(self.project.resolve('.env.example').exists())

    def test_refuses_filesystem_root(self):
        with self.assertRaises(PathError):
            Project('/')


if __name__ == '__main__':
    unittest.main()
