"""Small searchable command palette anchored to the workspace toolbar."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gtk  # noqa: E402


@dataclass(frozen=True)
class Command:
    title: str
    detail: str
    callback: Callable[[], None]
    keywords: str = ''


class CommandPalette(Gtk.SearchEntry):
    """A searchable, keyboard navigable command list."""

    def __init__(self):
        super().__init__(placeholder_text='Search commands  Ctrl+Shift+P',
                         width_chars=26, css_classes=['kodex-command-search'])
        self.commands: list[Command] = []
        self.rows: list[Gtk.ListBoxRow] = []
        self.selected = 0
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE,
                                   css_classes=['kodex-palette-list'])
        self.listbox.connect('row-activated', self._activated)
        scroll = Gtk.ScrolledWindow(min_content_width=440, max_content_height=440,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(self.listbox)
        self.popover = Gtk.Popover(child=scroll, position=Gtk.PositionType.BOTTOM)
        self.popover.set_parent(self)
        self.connect('search-changed', self._filter)
        self.connect('activate', self._accept)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_pressed)
        self.add_controller(keys)

    def set_commands(self, commands: list[Command]) -> None:
        self.commands = commands
        self._filter()

    def open(self) -> None:
        self.set_text('')
        self.popover.popup()
        self.grab_focus()
        self._filter()

    def close(self) -> None:
        self.popover.popdown()
        self.set_text('')

    def _filter(self, *_args) -> None:
        while child := self.listbox.get_first_child():
            self.listbox.remove(child)
        query = self.get_text().strip().casefold()
        self.rows.clear()
        for command in self.commands:
            searchable = f'{command.title} {command.detail} {command.keywords}'.casefold()
            if query and not all(part in searchable for part in query.split()):
                continue
            title = Gtk.Label(label=command.title, xalign=0, css_classes=['kodex-palette-title'])
            detail = Gtk.Label(label=command.detail, xalign=0, css_classes=['kodex-palette-detail'])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=12,
                          margin_end=12, margin_top=7, margin_bottom=7)
            box.append(title)
            box.append(detail)
            row = Gtk.ListBoxRow(child=box)
            row.command = command
            self.listbox.append(row)
            self.rows.append(row)
        self.selected = 0
        if self.rows:
            self.listbox.select_row(self.rows[0])

    def _key_pressed(self, _widget, keyval, _keycode, _state) -> bool:
        if keyval == 65307:  # Escape
            self.close()
            return True
        if keyval in (65362, 65364) and self.rows:
            self.selected = (self.selected + (1 if keyval == 65364 else -1)) % len(self.rows)
            self.listbox.select_row(self.rows[self.selected])
            return True
        return False

    def _accept(self, *_args) -> None:
        row = self.listbox.get_selected_row()
        if row is not None:
            self._run(row)

    def _activated(self, _listbox, row) -> None:
        self._run(row)

    def _run(self, row) -> None:
        command = getattr(row, 'command', None)
        self.close()
        if command is not None:
            command.callback()
