"""Two small pop-ups: quick open (type part of a file name) and go to line."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from .search import parse_position, rank_files  # noqa: E402


class QuickOpen(Adw.Dialog):
    """Ctrl+P. Type to narrow the project's files, Up/Down to choose, Enter to open."""

    def __init__(self, files: list[str], on_pick: Callable[[str], None]):
        super().__init__(title='Open file', content_width=560, content_height=420)
        self.files, self.on_pick = files, on_pick
        self.entry = Gtk.SearchEntry(placeholder_text='Type a file name', hexpand=True, margin_top=10, margin_bottom=6, margin_start=10, margin_end=10)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=['navigation-sidebar'])
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.list)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.append(self.entry)
        column.append(scroller)
        self.set_child(column)
        self.set_focus(self.entry)
        self.entry.connect('search-changed', lambda *_: self.fill())
        self.entry.connect('activate', lambda *_: self.pick_selected())
        self.list.connect('row-activated', lambda _list, row: self.pick(row))
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key)
        self.entry.add_controller(keys)
        self.fill()

    def fill(self) -> None:
        while (row := self.list.get_row_at_index(0)) is not None:
            self.list.remove(row)
        for path in rank_files(self.files, self.entry.get_text()):
            row = Gtk.ListBoxRow(child=Gtk.Label(label=path, xalign=0, ellipsize=1, margin_top=4, margin_bottom=4, margin_start=8, margin_end=8))
            row.rel = path  # type: ignore[attr-defined]
            self.list.append(row)
        first = self.list.get_row_at_index(0)
        if first is not None:
            self.list.select_row(first)

    def _key(self, _controller, keyval: int, _code: int, _state: int) -> bool:
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            current = self.list.get_selected_row()
            index = (current.get_index() if current else -1) + (1 if keyval == Gdk.KEY_Down else -1)
            row = self.list.get_row_at_index(max(index, 0))
            if row is not None:
                self.list.select_row(row)
                row.grab_focus()
                self.entry.grab_focus()
            return True
        return False

    def pick_selected(self) -> None:
        row = self.list.get_selected_row()
        if row is not None:
            self.pick(row)

    def pick(self, row: Gtk.ListBoxRow) -> None:
        rel = row.rel  # type: ignore[attr-defined]
        self.close()
        GLib.idle_add(lambda: (self.on_pick(rel), False)[1])


def ask_line(parent: Gtk.Widget | None, total: int, on_go: Callable[[int, int], None]) -> None:
    """Prompt for 'line' or 'line:column' and call on_go(line, column). Anything else keeps the prompt open."""
    dialog = Adw.AlertDialog.new('Go to line', f'A line from 1 to {total}, or line:column.')
    entry = Gtk.Entry(placeholder_text='12 or 12:5', activates_default=True)
    dialog.set_extra_child(entry)
    dialog.add_response('cancel', 'Cancel')
    dialog.add_response('go', 'Go')
    dialog.set_response_appearance('go', Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response('go')
    dialog.set_close_response('cancel')

    def finish(source: Adw.AlertDialog, result) -> None:
        try:
            chosen = source.choose_finish(result)
        except GLib.Error:
            return
        if chosen != 'go':
            return
        position = parse_position(entry.get_text(), total)
        if position is None:
            ask_line(parent, total, on_go)
        else:
            on_go(*position)

    dialog.choose(parent, None, finish)
    entry.grab_focus()
