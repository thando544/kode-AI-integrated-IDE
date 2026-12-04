"""One editable code view (one per open tab): gutter, live syntax colours and the current-line highlight."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  

from . import ui_layout, ui_theme  # noqa: E402
from .documents import Document  # noqa: E402
from .highlight import KINDS, tokenize  # noqa: E402
from .languages_more import language_for  # noqa: E402
from .ui_find import FindBar  # noqa: E402
from .ui_keys import EditKeys, as_iter  # noqa: E402
from .ui_marks import Marks, gutter_width  # noqa: E402

BIG = 200_000  # beyond this many characters, recolour less often while typing


class CodeView(EditKeys, Marks, Gtk.Box):
    def __init__(self, document: Document, on_edit: Callable[[str], None], on_cursor: Callable[[int, int], None],
                 on_reload: Callable[[], None]):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.on_edit, self.on_cursor = on_edit, on_cursor
        self.editable = document.editable
        self.language = language_for(document.rel)
        self.language_name = self.language.name if self.language else None
        self.cursor = (1, 1)
        self._loading, self._timer, self._lines = False, 0, 0
        parts = ui_layout.build(document.rel.replace('/', '  ›  '), document.editable, on_reload)
        self.path_label, self.chip, self.note, self.reload_button = parts.path_label, parts.chip, parts.note, parts.reload_button
        self.buffer, self.gutter_buffer, self.view, self.gutter, self.scroller = parts.buffer, parts.gutter_buffer, parts.view, parts.gutter, parts.scroller
        self.append(parts.bar)
        self.append(parts.body)
        self.chip.set_label(self.language_name or 'Plain text')
        self.chip.set_visible(True)
        table = self.buffer.get_tag_table()
        for name in ('cline', *KINDS, 'agent-read'):  # later tags win, so the assistant marker sits above everything
            table.add(Gtk.TextTag(name=name))
        self.attach_keys()
        self.find = FindBar(self.buffer, self.view, self.editable, self.focus_text)
        self.insert_child_after(self.find, parts.bar)
        self.buffer.connect('changed', self._changed)
        self.buffer.connect('notify::cursor-position', self._moved)
        ui_theme.on_change(self.recolor)
        self.recolor()
        self.set_text(document.text)
        if not document.editable:
            self.note.set_label('Read-only')
            self.note.set_tooltip_text(document.reason)
            self.note.set_visible(True)

    def text(self) -> str:
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), False)

    def set_text(self, text: str, keep_position: bool = False) -> None:
        """Replace everything without it counting as the person's typing or as an undoable edit."""
        offset = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
        self._loading = True
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
        self._loading = False
        self._sync_gutter()
        self._retokenize()
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(min(offset, self.buffer.get_char_count()) if keep_position else 0))
        self._moved()

    def _changed(self, _buffer: Gtk.TextBuffer) -> None:
        if self._loading:
            return
        self.clear_highlight()
        self.on_edit(self.text())
        self._sync_gutter()
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(1000 if self.buffer.get_char_count() > BIG else 200, self._tokens_due)

    def _tokens_due(self) -> bool:
        self._timer = 0
        self._retokenize()
        return False

    def _retokenize(self) -> None:
        start, end = self.buffer.get_start_iter(), self.buffer.get_end_iter()
        for kind in KINDS:
            self.buffer.remove_tag_by_name(kind, start, end)
        for first, last, kind in tokenize(self.text(), self.language):
            self.buffer.apply_tag_by_name(kind, self.buffer.get_iter_at_offset(first), self.buffer.get_iter_at_offset(last))

    def _sync_gutter(self) -> None:
        lines = self.buffer.get_line_count()
        if lines != self._lines:
            self._lines = lines
            self.gutter_buffer.set_text('\n'.join(str(n) for n in range(1, lines + 1)))
            self.gutter.set_size_request(gutter_width(lines, ui_theme.font_size()), -1)

    def _moved(self, *_args: object) -> None:
        cursor = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        self.cursor = (cursor.get_line() + 1, cursor.get_line_offset() + 1)
        self.buffer.remove_tag_by_name('cline', self.buffer.get_start_iter(), self.buffer.get_end_iter())
        if not self.buffer.get_has_selection():
            first, last = cursor.copy(), cursor.copy()
            first.set_line_offset(0)
            if not last.ends_line():
                last.forward_to_line_end()
            last.forward_char()
            self.buffer.apply_tag_by_name('cline', first, last)
        self.on_cursor(*self.cursor)

    def focus_text(self) -> None:
        self.view.grab_focus()

    def show_find(self, replace: bool = False) -> None:
        self.find.open(replace)

    def find_step(self, direction: int) -> None:
        """F3 / Shift+F3. Opens the bar first when it is hidden and nothing has been searched for yet."""
        if not self.find.get_visible():
            self.find.open()
        else:
            self.find.step(direction)

    def line_count(self) -> int:
        return self.buffer.get_line_count()

    def go_to(self, line: int, column: int = 1) -> None:
        """Put the caret on a 1-based line and column (clamped to the text) and scroll it into view."""
        line = min(max(line, 1), self.buffer.get_line_count())
        cursor = as_iter(self.buffer.get_iter_at_line(line - 1))
        cursor.set_line_offset(min(max(column, 1) - 1, max(cursor.get_chars_in_line() - 1, 0)))
        self.buffer.place_cursor(cursor)
        mark = self.buffer.create_mark(None, cursor, True)

        def scroll() -> bool:
            self.view.scroll_to_mark(mark, 0.1, True, 0.0, 0.4)
            self.buffer.delete_mark(mark)
            return False

        GLib.idle_add(scroll)
        self.view.grab_focus()

    def dispose(self) -> None:
        ui_theme.off_change(self.recolor)
        self.find.dispose()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
