import os
import tempfile
import unittest
from pathlib import Path

from kodex_ide.tree_data import list_children

from .fixtures import make_project


class TreeDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.project = make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_folders_first_then_files_case_insensitive(self):
        names = [name for name, _rel, _dir in list_children(self.project, '')]
        self.assertEqual(names, ['src', '.env.example', 'package.json', 'README.md'])

    def test_secrets_and_dependency_folders_are_hidden(self):
        names = [name for name, _rel, _dir in list_children(self.project, '')]
        self.assertNotIn('.env', names)
        self.assertNotIn('node_modules', names)

    def test_paths_are_relative_and_nested(self):
        self.assertEqual(list_children(self.project, 'src'), [('app.py', 'src/app.py', False)])
        self.assertEqual(list_children(self.project, '')[0], ('src', 'src', True))

    def test_symlinks_are_not_listed(self):
        os.symlink(self.root / 'README.md', self.root / 'link.md')
        os.symlink(self.root / 'src', self.root / 'srclink')
        names = [name for name, _rel, _dir in list_children(self.project, '')]
        self.assertNotIn('link.md', names)
        self.assertNotIn('srclink', names)

    def test_missing_folder_gives_an_empty_list(self):
        self.assertEqual(list_children(self.project, 'nope'), [])


if __name__ == '__main__':
    unittest.main()
