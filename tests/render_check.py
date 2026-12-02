"""Builds the real window with sample content and saves a PNG. Run by hand: python3 -m tests.render_check OUT.png [theme-key]

Uses a throw-away settings file, so it never touches your real preferences. Needs a graphical session; not part of the unit tests.
"""
import sys
import tempfile
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from kodex_ide.app import Window  # noqa: E402
from kodex_ide.settings import Settings  # noqa: E402

REPLY = """## What this project does
This is a tiny **calculator**. `add()` lives in `src/calc.py`:

```python
def add(a, b):
    return a - b   # bug: subtracts
```

- `add()` subtracts instead of adding
- `main()` prints `add(2, 3)`"""

DIFF = '--- a/src/calc.py\n+++ b/src/calc.py\n@@ -1,3 +1,3 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n \n'


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else '/tmp/kodex-ide.png'
    theme = sys.argv[2] if len(sys.argv) > 2 else 'kodex-dark'
    settings = Settings(Path(tempfile.mkdtemp()) / 'settings.json')
    settings.values['theme'] = theme
    app = Adw.Application(application_id='dev.kodex.ide.render')

    def activate(application: Adw.Application) -> None:
        window = Window(application, '/tmp/kodex-demo', settings)
        window.set_default_size(1360, 840)
        window.present()

        def stage() -> bool:
            window.open_file('README.md')
            window.open_file('src/calc.py')
            window.editor.view_for('src/calc.py').highlight(1, 2)
            chat = window.chat
            chat.user('Fix the bug in add()')
            chat.step('read_file', {'path': 'src/calc.py', 'start': 1, 'end': 9})
            chat.step_result('read_file', {'total_lines': 9})
            chat.assistant(REPLY)
            chat.approval('edit_file src/calc.py', DIFF, lambda allowed: None)
            window.tree.select('src/calc.py')
            GLib.timeout_add(1800, snapshot)
            return False

        def snapshot() -> bool:
            paintable = Gtk.WidgetPaintable.new(window)
            width, height = window.get_width(), window.get_height()
            node_snapshot = Gtk.Snapshot()
            paintable.snapshot(node_snapshot, width, height)
            texture = window.get_native().get_renderer().render_texture(node_snapshot.to_node(), None)
            texture.save_to_png(out)
            print(f'saved {out} ({width}x{height}, theme {theme})')
            application.quit()
            return False

        GLib.timeout_add(1200, stage)

    app.connect('activate', activate)
    app.run([])


if __name__ == '__main__':
    main()
