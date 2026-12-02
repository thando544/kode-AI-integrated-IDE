import unittest

from kodex_ide.editing import dedent_lines, indent_after_newline, indent_lines, tab_insert, toggle_comment


class EditingTests(unittest.TestCase):
    def test_newline_keeps_indent(self):
        self.assertEqual(indent_after_newline('    x = 1'), '    ')
        self.assertEqual(indent_after_newline('x = 1'), '')
        self.assertEqual(indent_after_newline('\tx = 1'), '\t')

    def test_newline_goes_deeper_after_an_opener(self):
        self.assertEqual(indent_after_newline('def f():'), '    ')
        self.assertEqual(indent_after_newline('    if x:'), '        ')
        self.assertEqual(indent_after_newline('function f() {'), '    ')
        self.assertEqual(indent_after_newline('items = ['), '    ')
        self.assertEqual(indent_after_newline('if x:   '), '    ')  # trailing spaces do not hide the colon

    def test_a_colon_inside_a_value_is_not_an_opener_unless_it_ends_the_line(self):
        self.assertEqual(indent_after_newline('d = {"a": 1}'), '')
        self.assertEqual(indent_after_newline('url = "http://x"'), '')

    def test_tab_stops(self):
        self.assertEqual(tab_insert(0), '    ')
        self.assertEqual(tab_insert(1), '   ')
        self.assertEqual(tab_insert(4), '    ')
        self.assertEqual(tab_insert(7), ' ')

    def test_indent_and_dedent_selection(self):
        self.assertEqual(indent_lines(['a', '', 'b']), ['    a', '', '    b'])
        self.assertEqual(dedent_lines(['    a', '  b', 'c', '\td']), ['a', 'b', 'c', 'd'])

    def test_comment_toggle_round_trip(self):
        lines = ['def f():', '    return 1', '']
        commented = toggle_comment(lines, 'Python')
        self.assertEqual(commented, ['# def f():', '#     return 1', ''])
        self.assertEqual(toggle_comment(commented, 'Python'), lines)

    def test_comment_aligns_to_the_shallowest_line(self):
        self.assertEqual(toggle_comment(['    a', '        b'], 'JavaScript'), ['    // a', '    //     b'])

    def test_partly_commented_selection_gets_commented_not_uncommented(self):
        self.assertEqual(toggle_comment(['# a', 'b'], 'Python'), ['# # a', '# b'])

    def test_unknown_language_is_left_alone(self):
        self.assertEqual(toggle_comment(['a'], None), ['a'])
        self.assertEqual(toggle_comment(['a'], 'JSON'), ['a'])


if __name__ == '__main__':
    unittest.main()
