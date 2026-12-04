from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from kodex_ide.explorer_ops import create_file, create_folder, delete_item, rename_item
from kodex_ide.safety import PathError, Project


class ExplorerOperationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'project'
        self.root.mkdir()
        (self.root / 'src').mkdir()
        self.project = Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_file_and_folder_inside_project(self):
        self.assertEqual(create_file(self.project, 'src/new.py'), 'src/new.py')
        self.assertEqual(create_folder(self.project, 'src/new_folder'), 'src/new_folder')
        self.assertTrue((self.root / 'src/new.py').is_file())
        self.assertTrue((self.root / 'src/new_folder').is_dir())

    def test_create_refuses_existing_and_escape_paths(self):
        (self.root / 'src/existing.py').touch()
        with self.assertRaises(PathError):
            create_file(self.project, 'src/existing.py')
        with self.assertRaises(PathError):
            create_folder(self.project, '../outside')

    def test_create_refuses_secret_names_and_missing_parents(self):
        with self.assertRaises(PathError):
            create_file(self.project, '.env')
        with self.assertRaises(PathError):
            create_file(self.project, 'missing/file.py')

    def test_rename_and_delete_files_and_folders(self):
        (self.root / 'src/old.py').write_text('safe')
        self.assertEqual(rename_item(self.project, 'src/old.py', 'new.py'), 'src/new.py')
        delete_item(self.project, 'src/new.py')
        (self.root / 'src/folder').mkdir()
        (self.root / 'src/folder/data.txt').touch()
        delete_item(self.project, 'src/folder')
        self.assertFalse((self.root / 'src/new.py').exists())
        self.assertFalse((self.root / 'src/folder').exists())

    def test_rename_refuses_overwrite_and_invalid_names(self):
        (self.root / 'src/a').touch()
        (self.root / 'src/b').touch()
        with self.assertRaises(PathError):
            rename_item(self.project, 'src/a', 'b')
        with self.assertRaises(PathError):
            rename_item(self.project, 'src/a', '../b')

    @unittest.skipUnless(hasattr(os, 'symlink'), 'symlinks not supported')
    def test_operations_refuse_symlinks_without_touching_targets(self):
        outside = Path(self.tmp.name) / 'outside.txt'
        outside.write_text('leave me')
        os.symlink(outside, self.root / 'link')
        with self.assertRaises(PathError):
            delete_item(self.project, 'link')
        self.assertEqual(outside.read_text(), 'leave me')


if __name__ == '__main__':
    unittest.main()
