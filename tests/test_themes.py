import re
import unittest

from kodex_ide.highlight import KINDS
from kodex_ide.themes import BY_KEY, THEMES, contrast, luminance, resolve, rgba

HEX = re.compile(r'^#[0-9a-f]{6}$')


class ThemeTests(unittest.TestCase):
    def test_every_colour_is_valid_hex(self):
        for theme in THEMES:
            for name in ('bg', 'fg', 'gutter', 'panel', 'side', 'sel', 'line', 'accent', 'accent_fg', *theme.syntax):
                value = getattr(theme, name, name)
                self.assertRegex(value, HEX, f'{theme.key}: {name}')

    def test_keys_are_unique_and_every_syntax_kind_has_a_colour(self):
        self.assertEqual(len({t.key for t in THEMES}), len(THEMES))
        for theme in THEMES:
            self.assertEqual(len(theme.syntax), len(KINDS))
            for kind in KINDS:
                self.assertRegex(theme.color(kind), HEX)

    def test_dark_flag_matches_background(self):
        for theme in THEMES:
            self.assertEqual(theme.dark, luminance(theme.bg) < 0.3, theme.key)

    def test_text_is_readable(self):
        for theme in THEMES:
            self.assertGreaterEqual(contrast(theme.fg, theme.bg), 4.5, f'{theme.key} text')
            self.assertGreaterEqual(contrast(theme.accent_fg, theme.accent), 3.0, f'{theme.key} button text')

    def test_syntax_colours_are_visible(self):
        # A floor for "you can see it". Comments are meant to be quiet, so the floor is low.
        for theme in THEMES:
            for kind in KINDS:
                floor = 2.0 if kind == 'comment' else 3.0
                self.assertGreaterEqual(contrast(theme.color(kind), theme.bg), floor, f'{theme.key} {kind}')

    def test_line_numbers_do_not_disappear(self):
        for theme in THEMES:
            self.assertGreaterEqual(contrast(theme.gutter, theme.bg), 1.8, theme.key)

    def test_resolve_follows_system_for_auto_and_unknown(self):
        self.assertEqual(resolve('system', True).key, 'kodex-dark')
        self.assertEqual(resolve('system', False).key, 'kodex-light')
        self.assertEqual(resolve('nope', False).key, 'kodex-light')
        self.assertEqual(resolve('dracula', False).key, 'dracula')
        self.assertIn('nord', BY_KEY)

    def test_rgba(self):
        self.assertEqual(rgba('#ff8000', 0.5), 'rgba(255, 128, 0, 0.5)')


if __name__ == '__main__':
    unittest.main()
