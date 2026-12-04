"""Window behaviour about the look of things and about closing: theme, text size, status bar updates, quit prompts."""
from __future__ import annotations

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk  # noqa: E402

from . import ui_theme  # noqa: E402
from .settings import Settings  # noqa: E402
from .themes import SYSTEM  # noqa: E402
from .ui_dialogs import ask  # noqa: E402

DEFAULT_FONT = 11


class ChromeActions:
    """Mixin for Window. Needs: settings, status, tree, editor, menu, title_widget."""

    settings: Settings

    def dirty_changed(self, files: set[str]) -> None:
        self.tree.mark_dirty(files)  # type: ignore[attr-defined]
        self.title_widget.set_title(('● ' if files else '') + 'KODEX IDE')  # type: ignore[attr-defined]

    def cursor_moved(self, rel: str, line: int, column: int) -> None:
        if rel == self.editor.current():  # type: ignore[attr-defined]
            self.status.show_cursor(line, column)  # type: ignore[attr-defined]

    def tab_changed(self, rel: str | None) -> None:
        status = self.status  # type: ignore[attr-defined]
        status.show_file(rel)
        view = self.editor.view_for(rel) if rel else None  # type: ignore[attr-defined]
        if view:
            status.show_cursor(*view.cursor)

    def choose_theme(self, key: str) -> None:
        ui_theme.set_theme(key)
        self.refresh_menu()

    def change_font(self, delta: int) -> None:
        ui_theme.set_font_size(ui_theme.font_size() + delta)
        self.refresh_menu()

    def reset_font(self) -> None:
        ui_theme.set_font_size(DEFAULT_FONT)
        self.refresh_menu()

    def refresh_menu(self) -> None:
        self.menu.show(str(self.settings.get('theme')) or SYSTEM, ui_theme.font_size())  # type: ignore[attr-defined]
        self.status.show_zoom(ui_theme.font_size())  # type: ignore[attr-defined]

    def close_request(self, _window: Gtk.Window) -> bool:
        """True keeps the window open while a question is on screen."""
        unsaved = self.editor.unsaved()  # type: ignore[attr-defined]
        if not unsaved:
            self.tree.close()  # type: ignore[attr-defined]
            self.terminal_panel.close()  # type: ignore[attr-defined]
            return False
        names = ', '.join(unsaved[:4]) + ('…' if len(unsaved) > 4 else '')
        ask(self, 'Quit with unsaved changes?', f'These files have changes that are not saved: {names}',  # type: ignore[arg-type]
            [('cancel', 'Cancel', None), ('quit', 'Discard and quit', 'destructive'), ('save', 'Save all and quit', 'suggested')],
            'save', 'cancel', self._quit_answer)
        return True

    def _quit_answer(self, choice: str) -> None:
        if choice == 'save':
            self.editor.save_all()  # type: ignore[attr-defined]
            if self.editor.unsaved():  # type: ignore[attr-defined]
                return  # a save was refused (for example the file changed on disk), so stay open and lose nothing
        if choice in ('save', 'quit'):
            self.tree.close()  # type: ignore[attr-defined]
            self.terminal_panel.close()  # type: ignore[attr-defined]
            self.destroy()  # type: ignore[attr-defined]
