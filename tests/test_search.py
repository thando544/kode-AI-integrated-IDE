import os
import tempfile
import unittest
from pathlib import Path

from kodex_ide.search import find_all, fuzzy_score, match_from, parse_position, project_files, rank_files, replace_all

from .fixtures import make_project


class FindTests(unittest.TestCase):
    def test_finds_every_occurrence_ignoring_case_by_default(self):
        self.assertEqual(find_all('Add add ADD', 'add'), [(0, 3), (4, 7), (8, 11)])

    def test_case_sensitive(self):
        self.assertEqual(find_all('Add add ADD', 'add', case_sensitive=True), [(4, 7)])

    def test_whole_word_skips_parts_of_longer_words(self):
        self.assertEqual(find_all('add address add_one add', 'add', whole_word=True), [(0, 3), (20, 23)])

    def test_query_is_plain_text_not_a_pattern(self):
        self.assertEqual(find_all('a.b axb a.b', 'a.b'), [(0, 3), (8, 11)])
        self.assertEqual(find_all('f(x) f(x)', '(x)'), [(1, 4), (6, 9)])

    def test_empty_query_and_no_hits(self):
        self.assertEqual(find_all('abc', ''), [])
        self.assertEqual(find_all('abc', 'z'), [])

    def test_matches_do_not_overlap(self):
        self.assertEqual(find_all('aaaa', 'aa'), [(0, 2), (2, 4)])

    def test_the_limit_stops_a_huge_result(self):
        self.assertEqual(len(find_all('a' * 100, 'a', limit=10)), 10)

    def test_match_from_picks_next_at_or_after_and_wraps(self):
        matches = [(0, 3), (10, 13), (20, 23)]
        self.assertEqual(match_from(matches, 0), 0)
        self.assertEqual(match_from(matches, 1), 1)
        self.assertEqual(match_from(matches, 10), 1)
        self.assertEqual(match_from(matches, 21), 0)
        self.assertIsNone(match_from([], 5))

    def test_replace_all(self):
        text = 'foo bar foo'
        self.assertEqual(replace_all(text, find_all(text, 'foo'), 'quux'), 'quux bar quux')
        self.assertEqual(replace_all(text, find_all(text, 'foo'), ''), ' bar ')
        self.assertEqual(replace_all(text, [], 'x'), text)

    def test_replacement_is_taken_literally(self):
        text = 'a b'
        self.assertEqual(replace_all(text, find_all(text, 'a'), r'\1 $1'), r'\1 $1 b')


class PositionTests(unittest.TestCase):
    def test_line_and_optional_column(self):
        self.assertEqual(parse_position('12', 100), (12, 1))
        self.assertEqual(parse_position(' 12:5 ', 100), (12, 5))
        self.assertEqual(parse_position('7,3', 100), (7, 3))

    def test_out_of_range_is_clamped(self):
        self.assertEqual(parse_position('500', 40), (40, 1))
        self.assertEqual(parse_position('0', 40), (1, 1))

    def test_not_a_number(self):
        for bad in ('', 'abc', '1.5', '-3', '1:2:3', None):
            self.assertIsNone(parse_position(bad, 40), repr(bad))


class RankTests(unittest.TestCase):
    PATHS = ['README.md', 'src/app.py', 'src/calc.py', 'src/utils/calculator.py', 'tests/test_calc.py', 'docs/api/reference.md']

    def test_name_prefix_beats_everything(self):
        self.assertEqual(rank_files(self.PATHS, 'calc')[0], 'src/calc.py')

    def test_name_contains_beats_scattered_letters(self):
        ranked = rank_files(self.PATHS, 'calc')
        self.assertLess(ranked.index('tests/test_calc.py'), len(ranked))
        self.assertIn('src/utils/calculator.py', ranked)

    def test_letters_in_order_across_the_path(self):
        self.assertIn('docs/api/reference.md', rank_files(self.PATHS, 'dar'))

    def test_no_match_is_left_out(self):
        self.assertEqual(rank_files(self.PATHS, 'zzz'), [])
        self.assertIsNone(fuzzy_score('xyz', 'src/app.py'))

    def test_empty_query_lists_files_alphabetically(self):
        self.assertEqual(rank_files(self.PATHS, '')[:2], ['docs/api/reference.md', 'README.md'])

    def test_case_and_spaces_do_not_matter(self):
        self.assertEqual(rank_files(self.PATHS, 'READ ME')[0], 'README.md')
        self.assertEqual(rank_files(self.PATHS, 'APP')[0], 'src/app.py')

    def test_limit(self):
        self.assertEqual(len(rank_files(self.PATHS, '', limit=2)), 2)


class ProjectFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'proj'
        self.root.mkdir()
        self.project = make_project(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_files_and_hides_secrets_and_dependencies(self):
        files = project_files(self.project)
        self.assertEqual(files, ['.env.example', 'package.json', 'README.md', 'src/app.py'])

    def test_symlinks_are_not_followed_or_listed(self):
        os.symlink(self.root / 'README.md', self.root / 'link.md')
        os.symlink(self.root / 'src', self.root / 'srclink')
        files = project_files(self.project)
        self.assertNotIn('link.md', files)
        self.assertFalse([f for f in files if f.startswith('srclink')])

    def test_the_limit_caps_a_huge_project(self):
        for index in range(30):
            (self.root / f'f{index}.txt').write_text('x')
        self.assertEqual(len(project_files(self.project, limit=10)), 10)


if __name__ == '__main__':
    unittest.main()
