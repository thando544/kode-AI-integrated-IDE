import re
import unittest

from kodex_ide.filetypes import PALETTE
from kodex_ide.themes import THEMES
from kodex_ide.ui_css import build_css


class CssTests(unittest.TestCase):
    def test_no_placeholders_are_left_unfilled(self):
        for theme in THEMES:
            css = build_css(theme, 11)
            self.assertNotIn('$', css, theme.key)
            self.assertNotIn('None', css, theme.key)

    def test_braces_are_balanced(self):
        for theme in THEMES:
            css = build_css(theme, 11)
            self.assertEqual(css.count('{'), css.count('}'), theme.key)

    def test_theme_colours_reach_the_stylesheet(self):
        for theme in THEMES:
            css = build_css(theme, 11)
            for color in (theme.bg, theme.fg, theme.accent, theme.panel, theme.side):
                self.assertIn(color, css, f'{theme.key} {color}')

    def test_font_size_is_used(self):
        self.assertIn('font-size: 15pt', build_css(THEMES[0], 15))

    def test_every_badge_colour_has_a_rule(self):
        css = build_css(THEMES[0], 11)
        for key in PALETTE:
            self.assertIn(f'.kodex-badge-{key} ', css)

    def test_every_theme_has_a_swatch_and_the_file_bar_is_styled(self):
        css = build_css(THEMES[0], 11)
        for theme in THEMES:
            self.assertIn(f'.kodex-swatch-{theme.key} ', css)
        self.assertIn('.kodex-swatch-system', css)
        self.assertIn('.kodex-filebar', css)

    def test_only_properties_gtk_understands(self):
        # GTK rejects unknown properties with a warning. These are the ones that bit us before.
        for theme in THEMES:
            css = build_css(theme, 11)
            for bad in ('overflow', 'box-shadow: none !important', 'cursor:', 'transition-property'):
                self.assertNotIn(bad, css)

    def test_rgba_values_are_well_formed(self):
        for match in re.findall(r'rgba\([^)]*\)', build_css(THEMES[0], 11)):
            self.assertRegex(match, r'^rgba\(\d+, \d+, \d+, [0-9.]+\)$')


if __name__ == '__main__':
    unittest.main()
