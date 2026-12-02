"""Parts of the code view that are about looks and the assistant: reading marker, notices and recolouring."""
from __future__ import annotations

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  # noqa: E402

from . import ui_theme  # noqa: E402
from .highlight import KINDS  # noqa: E402
from .ui_keys import as_iter  # noqa: E402


def gutter_width(lines: int, points: int) -> int:
    return max(3, len(str(lines))) * round(points * 0.82) + 30


class Marks:
    """Mixin for CodeView. Needs self.buffer, self.view, self.gutter, self.chip, self.note, self.reload_button, self.editable, self._lines."""

    buffer: Gtk.TextBuffer
    view: Gtk.TextView
    gutter: Gtk.TextView
    chip: Gtk.Label
    note: Gtk.Label
    reload_button: Gtk.Button
    editable: bool
    _lines: int

    def clear_highlight(self) -> None:
        self.buffer.remove_tag_by_name('agent-read', self.buffer.get_start_iter(), self.buffer.get_end_iter())
        self.chip.set_visible(False)

    def highlight(self, first: int, last: int) -> None:
        """Mark lines first..last (1-based) as being read by the assistant and scroll them into view."""
        self.clear_highlight()
        total = self.buffer.get_line_count()
        if first < 1 or first > total:
            return
        last = min(max(last, first), total)
        start = as_iter(self.buffer.get_iter_at_line(first - 1))
        end = self.buffer.get_end_iter() if last >= total else as_iter(self.buffer.get_iter_at_line(last))
        self.buffer.apply_tag_by_name('agent-read', start, end)
        self.chip.set_label(f'KODEX reading lines {first}–{last}')
        self.chip.set_visible(True)
        mark = self.buffer.create_mark(None, start, True)

        def scroll() -> bool:
            self.view.scroll_to_mark(mark, 0.05, True, 0.0, 0.2)
            self.buffer.delete_mark(mark)
            return False

        GLib.idle_add(scroll)

    def show_changed_on_disk(self, changed: bool) -> None:
        self.reload_button.set_visible(changed)
        if changed:
            self.note.set_label('Changed on disk')
            self.note.set_visible(True)
        elif self.editable:
            self.note.set_visible(False)

    def recolor(self) -> None:
        theme = ui_theme.current()
        table = self.buffer.get_tag_table()
        for kind in KINDS:
            tag = table.lookup(kind)
            tag.set_property('foreground', theme.color(kind))
            tag.set_property('style', 2 if kind == 'comment' else 0)
        table.lookup('cline').set_property('paragraph-background', theme.line)
        table.lookup('agent-read').set_property('background', ui_theme.surface()['hl'])
        self.gutter.set_size_request(gutter_width(self._lines or 1, ui_theme.font_size()), -1)
