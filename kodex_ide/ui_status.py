"""The thin bar at the bottom: a message on the left, then cursor position, language and zoom on the right."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gtk  # noqa: E402

from .filetypes import IMAGE_EXTENSIONS  # noqa: E402
from .languages_more import language_for  # noqa: E402


class StatusBar(Gtk.Box):
    def __init__(self):
        super().__init__(spacing=18, css_classes=['kodex-status'])
        self.message = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
        self.position = Gtk.Label(label='')
        self.language = Gtk.Label(label='')
        self.zoom = Gtk.Label(label='')
        self._listeners: list[Callable[[str], None]] = []
        self.history: list[str] = []
        for widget in (self.message, self.position, self.language, self.zoom):
            self.append(widget)

    def say(self, text: str) -> None:
        self.message.set_label(text)
        self.history.append(text)
        del self.history[:-500]
        for listener in tuple(self._listeners):
            listener(text)

    def listen(self, callback: Callable[[str], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def show_cursor(self, line: int, column: int) -> None:
        self.position.set_label(f'Ln {line}, Col {column}')

    def show_file(self, rel: str | None) -> None:
        self.position.set_label('')
        if rel is None:
            self.language.set_label('')
            return
        if Path(rel).suffix.casefold() in IMAGE_EXTENSIONS:
            self.language.set_label('Image preview')
            return
        lang = language_for(rel)
        self.language.set_label(lang.name if lang else 'Plain text')

    def show_zoom(self, points: int) -> None:
        self.zoom.set_label(f'{round(points / 11 * 100)}%')
