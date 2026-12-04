import json
import tempfile
import unittest
from pathlib import Path

from kodex_ide.settings import FONT_MAX, FONT_MIN, Settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'cfg' / 'settings.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_when_nothing_is_stored(self):
        settings = Settings(self.path)
        self.assertEqual(settings.get('theme'), 'system')
        self.assertEqual(settings.get('font_size'), 11)
        self.assertEqual(settings.get('provider'), 'ollama')
        self.assertEqual(settings.get('model'), 'qwen3:8b')

    def test_values_survive_a_restart(self):
        Settings(self.path).set('theme', 'dracula')
        again = Settings(self.path)
        self.assertEqual(again.get('theme'), 'dracula')

    def test_font_size_is_clamped(self):
        settings = Settings(self.path)
        settings.set('font_size', 500)
        self.assertEqual(settings.get('font_size'), FONT_MAX)
        settings.set('font_size', 1)
        self.assertEqual(settings.get('font_size'), FONT_MIN)

    def test_damaged_or_wrongly_typed_file_falls_back_to_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('{not json')
        self.assertEqual(Settings(self.path).get('theme'), 'system')
        self.path.write_text(json.dumps({'theme': 42, 'font_size': 'big', 'last_project': ['x'], 'extra': 1}))
        settings = Settings(self.path)
        self.assertEqual((settings.get('theme'), settings.get('font_size')), ('system', 11))
        self.assertNotIn('extra', settings.values)

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(KeyError):
            Settings(self.path).set('nope', 1)

    def test_workspace_pane_dimensions_are_persisted_and_clamped(self):
        settings = Settings(self.path)
        settings.set_workspace_layout(explorer_width=900, assistant_width=310, terminal_height=400)
        again = Settings(self.path)
        self.assertEqual(again.get('pane_explorer_width'), 520)
        self.assertEqual(again.get('pane_assistant_width'), 310)
        self.assertEqual(again.get('pane_terminal_height'), 400)

    def test_workspace_visibility_and_provider_selection_survive_restart(self):
        settings = Settings(self.path)
        settings.set('show_explorer', False)
        settings.set('show_chat', False)
        settings.set('terminal_visible', True)
        settings.set('provider', 'kodex')
        settings.set('model', 'kodex-test-model')
        again = Settings(self.path)
        self.assertFalse(again.get('show_explorer'))
        self.assertFalse(again.get('show_chat'))
        self.assertTrue(again.get('terminal_visible'))
        self.assertEqual(again.provider_values()['provider'], 'kodex')
        self.assertEqual(again.provider_values()['model'], 'kodex-test-model')


if __name__ == '__main__':
    unittest.main()
