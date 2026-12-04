import tempfile
import unittest
from pathlib import Path

from kodex_ide.ignore import IgnoreMatcher
from kodex_ide.safety import Project
from kodex_ide.tree_data import list_children


class IgnoreMatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        self.project = Project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_root_and_nested_rules_and_negation(self):
        (self.root / '.gitignore').write_text('*.log\n!keep.log\ncache/\n')
        (self.root / 'src').mkdir()
        (self.root / 'src' / '.gitignore').write_text('generated.py\n')
        matcher = IgnoreMatcher(self.project)
        self.assertTrue(matcher.ignored('debug.log'))
        self.assertFalse(matcher.ignored('keep.log'))
        self.assertTrue(matcher.ignored('cache', True))
        self.assertTrue(matcher.ignored('cache/data.txt'))
        self.assertTrue(matcher.ignored('src/generated.py'))
        self.assertFalse(matcher.ignored('src/normal.py'))

    def test_globs_do_not_cross_directory_boundaries_and_leading_slash_anchors(self):
        (self.root / '.gitignore').write_text('/build\nsrc/*.py\n')
        matcher = IgnoreMatcher(self.project)
        self.assertTrue(matcher.ignored('build', True))
        self.assertFalse(matcher.ignored('src/build', True))
        self.assertTrue(matcher.ignored('src/main.py'))
        self.assertFalse(matcher.ignored('src/nested/main.py'))

    def test_negation_cannot_reinclude_a_child_of_an_ignored_parent(self):
        (self.root / '.gitignore').write_text('cache/\n!cache/keep.txt\n')
        matcher = IgnoreMatcher(self.project)
        self.assertTrue(matcher.ignored('cache', True))
        self.assertTrue(matcher.ignored('cache/keep.txt'))

    def test_nested_ignore_rules_are_scoped_to_their_directory(self):
        (self.root / 'src').mkdir()
        (self.root / 'src' / '.gitignore').write_text('/generated.py\n')
        matcher = IgnoreMatcher(self.project)
        self.assertTrue(matcher.ignored('src/generated.py'))
        self.assertFalse(matcher.ignored('tests/generated.py'))

    def test_explorer_keeps_hidden_files_but_applies_ignore_rules(self):
        (self.root / '.gitignore').write_text('ignored/\n*.tmp\n')
        (self.root / '.hidden').write_text('visible')
        (self.root / 'ignored').mkdir()
        (self.root / 'ignored' / 'inside.py').write_text('ignored')
        (self.root / 'scratch.tmp').write_text('ignored')
        (self.root / 'visible.py').write_text('visible')
        names = [name for name, _rel, _is_dir in list_children(self.project, '')]
        self.assertIn('.hidden', names)
        self.assertIn('visible.py', names)
        self.assertNotIn('ignored', names)
        self.assertNotIn('scratch.tmp', names)


if __name__ == '__main__':
    unittest.main()
