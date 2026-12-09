import unittest

from kodex_ide.filetypes import BY_EXTENSION, BY_NAME, ICON_BY_KEY, PALETTE, badge_for, icon_for, letters_color, mix
from kodex_ide.themes import THEMES, contrast


class FileTypeTests(unittest.TestCase):
    def test_known_files(self):
        self.assertEqual(badge_for('app.py').text, 'PY')
        self.assertEqual(badge_for('App.TSX').key, 'ts')
        self.assertEqual(badge_for('diagram.SVGZ').key, 'img')
        self.assertEqual(badge_for('photo.avif').key, 'img')
        self.assertEqual(badge_for('Dockerfile').key, 'docker')
        self.assertEqual(badge_for('package.json').key, 'npm')
        self.assertEqual(badge_for('data.json').key, 'json')
        self.assertEqual(badge_for('README.md').key, 'md')
        self.assertEqual(badge_for('.env.example').text, 'ENV')

    def test_entrypoints_manifests_and_framework_files_are_recognized(self):
        self.assertEqual(badge_for('index.js').key, 'js')
        self.assertEqual(badge_for('index.ts').key, 'ts')
        self.assertEqual(badge_for('compose.yaml').key, 'docker')
        self.assertEqual(badge_for('Dockerfile.dev').key, 'docker')
        self.assertEqual(badge_for('vite.config.ts').key, 'ts')
        self.assertEqual(badge_for('go.mod').key, 'go')
        self.assertEqual(badge_for('Cargo.toml').key, 'rs')

    def test_icons_are_available_for_each_recognized_class(self):
        self.assertEqual(icon_for('photo.png'), 'image-x-generic-symbolic')
        self.assertEqual(icon_for('main.py'), 'applications-development-symbolic')
        self.assertEqual(icon_for('Dockerfile'), 'applications-system-symbolic')
        self.assertEqual(icon_for('README.md'), 'text-x-generic-symbolic')
        self.assertIn('lock', ICON_BY_KEY)

    def test_unknown_files_get_a_neutral_badge(self):
        for name in ('LICENSE.weird', 'noextension', '.hidden', 'a.unknownext'):
            self.assertEqual(badge_for(name).key, 'other', name)

    def test_every_badge_has_a_colour_and_a_short_label(self):
        everything = [*BY_EXTENSION.values(), *BY_NAME.values()]
        for badge in everything:
            self.assertIn(badge.key, PALETTE)
            self.assertLessEqual(len(badge.text), 3, badge)

    def test_letters_are_readable_on_every_theme_sidebar(self):
        for theme in THEMES:
            for key in PALETTE:
                ratio = contrast(letters_color(key, theme.dark), theme.side)
                self.assertGreaterEqual(ratio, 3.0, f'{theme.key}/{key}: {ratio:.2f}')

    def test_mix(self):
        self.assertEqual(mix('#000000', '#ffffff', 0.5), '#808080')
        self.assertEqual(mix('#102030', '#ffffff', 0), '#102030')


if __name__ == '__main__':
    unittest.main()
