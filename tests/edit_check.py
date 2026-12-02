"""Exercises real editing in the real window: typing, unsaved markers, saving, auto-indent, comments, undo, themes and the
assistant guard. Run by hand: python3 -m tests.edit_check   (needs a graphical session; works on a temporary copy of a project)
"""
import shutil
import sys
import tempfile
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, GLib  # noqa: E402

from kodex_ide.app import Window  # noqa: E402
from kodex_ide.settings import Settings  # noqa: E402
from kodex_ide import ui_theme  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = '') -> None:
    print(('PASS  ' if ok else 'FAIL  ') + name + (f'  [{detail}]' if detail and not ok else ''))
    if not ok:
        failures.append(name)


def run(window: Window, root: Path) -> None:
    target = root / 'src' / 'calc.py'
    window.open_file('src/calc.py')
    view = window.editor.view_for('src/calc.py')
    check('file opens in a tab, editable', view is not None and view.editable)
    buffer = view.buffer

    buffer.place_cursor(buffer.get_end_iter())
    buffer.insert_at_cursor('# typed by me\n')
    check('typing marks the file unsaved', window.docs.open['src/calc.py'].dirty)
    check('tab title shows the unsaved dot', window.editor.pages['src/calc.py'].get_title().startswith('●'), window.editor.pages['src/calc.py'].get_title())
    check('explorer is told which file is unsaved', 'src/calc.py' in window.tree.dirty)
    check('window title shows unsaved state', window.title_widget.get_title().startswith('●'))
    check('file on disk is untouched until saved', '# typed by me' not in target.read_text())

    reason = window.edit_guard('src/calc.py')
    check('assistant is blocked while there is unsaved typing', bool(reason) and 'unsaved' in reason, str(reason))
    check('assistant is not blocked on other files', window.edit_guard('README.md') is None)

    window.editor.save()
    check('save writes to disk', '# typed by me' in target.read_text())
    check('save clears the unsaved state', not window.docs.open['src/calc.py'].dirty)
    check('assistant allowed again after saving', window.edit_guard('src/calc.py') is None)

    buffer.place_cursor(buffer.get_end_iter())
    buffer.insert_at_cursor('def f():')
    view._key(None, Gdk.KEY_Return, 0, 0)
    buffer.insert_at_cursor('x = 1')
    last_line = view.text().split('\n')[-1]
    check('Enter after a colon indents the next line', last_line == '    x = 1', repr(last_line))

    buffer.select_range(buffer.get_iter_at_line(0)[1] if isinstance(buffer.get_iter_at_line(0), tuple) else buffer.get_iter_at_line(0),
                        buffer.get_iter_at_offset(10))
    view._key(None, Gdk.KEY_slash, 0, Gdk.ModifierType.CONTROL_MASK)
    check('Ctrl+/ comments the line', view.text().startswith('# def add'), view.text()[:20])
    view._key(None, Gdk.KEY_slash, 0, Gdk.ModifierType.CONTROL_MASK)
    check('Ctrl+/ again uncomments it', view.text().startswith('def add'), view.text()[:20])

    before = view.text()
    buffer.undo()
    check('undo reverses an edit', view.text() != before)

    window.editor.reload('src/calc.py')
    check('reload shows what is on disk and is clean', view.text() == target.read_text().replace('\r\n', '\n') and not window.docs.open['src/calc.py'].dirty)
    check('reload cannot be undone into old text', not buffer.get_can_undo())

    target.write_text('def add(a, b):\n    return a + b\n')
    window.editor.check_disk()
    check('a clean tab picks up an outside change automatically', 'a + b' in view.text())

    buffer.place_cursor(buffer.get_end_iter())
    buffer.insert_at_cursor('# mine\n')
    target.write_text('assistant wrote this\n')
    window.editor.check_disk()
    check('a tab with typing shows a banner instead of overwriting', view.reload_button.get_visible())
    check('...and keeps the typed text', '# mine' in view.text())
    check('...and the file on disk is untouched', target.read_text() == 'assistant wrote this\n')
    window.editor.reload('src/calc.py')

    ui_theme.set_theme('dracula')
    keyword = buffer.get_tag_table().lookup('keyword').get_property('foreground-rgba')
    check('switching theme recolours open code', abs(keyword.red - 1.0) < 0.02 and abs(keyword.green - 0.475) < 0.02, f'{keyword.to_string()}')
    check('theme choice is remembered', window.settings.get('theme') == 'dracula')
    ui_theme.set_font_size(15)
    check('text size is remembered and clamped', window.settings.get('font_size') == 15)
    ui_theme.set_theme('kodex-dark')
    ui_theme.set_font_size(11)

    window.editor.close_current()
    check('closing a clean tab works', not window.editor.views)
    print('\nRESULT:', 'ALL PASSED' if not failures else f'{len(failures)} FAILED: {failures}')


def main() -> None:
    work = Path(tempfile.mkdtemp())
    root = work / 'proj'
    shutil.copytree('/tmp/kodex-demo', root)
    settings = Settings(work / 'settings.json')
    settings.values['theme'] = 'kodex-dark'
    app = Adw.Application(application_id='dev.kodex.ide.editcheck')

    def activate(application: Adw.Application) -> None:
        window = Window(application, str(root), settings)
        window.present()

        def go() -> bool:
            try:
                run(window, root)
            except Exception as error:  # noqa: BLE001 - a crash is a failure we must see
                import traceback
                traceback.print_exc()
                failures.append(f'crash: {error}')
            application.quit()
            return False

        GLib.timeout_add(800, go)

    app.connect('activate', activate)
    app.run([])
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
