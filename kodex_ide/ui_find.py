"""The find and replace bar at the top of a code tab. The searching itself lives in search.py."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import ui_theme  # noqa: E402
from .search import find_all, match_from  # noqa: E402
from .themes import rgba  # noqa: E402

MAX_SEED = 100 


class FindBar(Gtk.Box):
    def __init__(self, buffer: Gtk.TextBuffer, view: Gtk.TextView, editable: bool, on_close: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=['kodex-findbar'], visible=False)
        self.buffer, self.view, self.editable, self.on_close = buffer, view, editable, on_close
        self.matches: list[tuple[int, int]] = []
        self.index: int | None = None
        self._pending = False
        table = buffer.get_tag_table()
        for name in ('find', 'find-current'):
            if table.lookup(name) is None:
                table.add(Gtk.TextTag(name=name))

        self.find_entry = Gtk.Entry(placeholder_text='Find', hexpand=True, width_chars=24)
        self.count = Gtk.Label(label='', width_chars=10, xalign=1, css_classes=['kodex-info'])
        previous = Gtk.Button(icon_name='go-up-symbolic', css_classes=['flat'], tooltip_text='Previous match (Shift+Enter)')
        following = Gtk.Button(icon_name='go-down-symbolic', css_classes=['flat'], tooltip_text='Next match (Enter, F3)')
        self.case = Gtk.ToggleButton(label='Aa', css_classes=['flat'], tooltip_text='Match case')
        self.word = Gtk.ToggleButton(label='ab', css_classes=['flat'], tooltip_text='Whole word')
        close = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat'], tooltip_text='Close (Esc)')
        top = Gtk.Box(spacing=4)
        for widget in (self.find_entry, self.count, previous, following, self.case, self.word, close):
            top.append(widget)
        self.append(top)

        self.replace_entry = Gtk.Entry(placeholder_text='Replace with', hexpand=True, width_chars=24)
        replace_one = Gtk.Button(label='Replace', css_classes=['flat'])
        replace_every = Gtk.Button(label='Replace all', css_classes=['flat'])
        self.replace_row = Gtk.Box(spacing=4, visible=False)
        for widget in (self.replace_entry, replace_one, replace_every):
            self.replace_row.append(widget)
        self.append(self.replace_row)

        self.find_entry.connect('changed', lambda *_: self.refresh(jump=True))
        self.find_entry.connect('activate', lambda *_: self.step(1))
        self.replace_entry.connect('activate', lambda *_: self.replace_current())
        for entry in (self.find_entry, self.replace_entry):
            keys = Gtk.EventControllerKey()
            keys.connect('key-pressed', self._key)
            entry.add_controller(keys)
        previous.connect('clicked', lambda *_: self.step(-1))
        following.connect('clicked', lambda *_: self.step(1))
        close.connect('clicked', lambda *_: self.close())
        self.case.connect('toggled', lambda *_: self.refresh(jump=True))
        self.word.connect('toggled', lambda *_: self.refresh(jump=True))
        replace_one.connect('clicked', lambda *_: self.replace_current())
        replace_every.connect('clicked', lambda *_: self.replace_everything())
        buffer.connect('changed', self._buffer_changed)
        ui_theme.on_change(self.recolor)
        self.recolor()

    def recolor(self) -> None:
        accent = ui_theme.current().accent
        table = self.buffer.get_tag_table()
        table.lookup('find').set_property('background', rgba(accent, 0.30))
        table.lookup('find-current').set_property('background', rgba(accent, 0.75))

    def dispose(self) -> None:
        ui_theme.off_change(self.recolor)

    # --- showing and hiding -------------------------------------------------------------------------------------

    def open(self, replace: bool = False) -> None:
        self.set_visible(True)
        self.replace_row.set_visible(replace and self.editable)
        bounds = self.buffer.get_selection_bounds()
        if bounds:
            picked = self.buffer.get_text(bounds[0], bounds[1], False)
            if picked and '\n' not in picked and len(picked) <= MAX_SEED:
                self.find_entry.set_text(picked)
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)
        self.refresh(jump=True)

    def close(self) -> None:
        self.set_visible(False)
        self._clear_tags()
        self.matches, self.index = [], None
        self.on_close()

    def _key(self, _controller, keyval: int, _code: int, state: int) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.SHIFT_MASK:
            self.step(-1)
            return True
        return False

    # --- finding ------------------------------------------------------------------------------------------------

    def _text(self) -> str:
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), False)

    def _cursor(self) -> int:
        """Where searching starts: the start of the selection, or the caret."""
        bounds = self.buffer.get_selection_bounds()
        mark = bounds[0] if bounds else self.buffer.get_iter_at_mark(self.buffer.get_insert())
        return mark.get_offset()

    def _clear_tags(self) -> None:
        start, end = self.buffer.get_start_iter(), self.buffer.get_end_iter()
        self.buffer.remove_tag_by_name('find', start, end)
        self.buffer.remove_tag_by_name('find-current', start, end)

    def _buffer_changed(self, _buffer: Gtk.TextBuffer) -> None:
        """Typing in the file moves every match, so recount once things settle (not on every key)."""
        if self.get_visible() and not self._pending:
            self._pending = True
            GLib.idle_add(self._settle)

    def _settle(self) -> bool:
        self._pending = False
        self.refresh(jump=False)
        return False

    def refresh(self, jump: bool = False) -> None:
        """Search again. With jump, select the first match at or after the cursor."""
        if not self.get_visible():
            return
        self.matches = find_all(self._text(), self.find_entry.get_text(), self.case.get_active(), self.word.get_active())
        self.index = match_from(self.matches, self._cursor()) if jump else self._index_of_selection()
        self._paint()
        if jump and self.index is not None:
            self._select(self.index)

    def _index_of_selection(self) -> int | None:
        bounds = self.buffer.get_selection_bounds()
        if not bounds:
            return None
        pair = (bounds[0].get_offset(), bounds[1].get_offset())
        return self.matches.index(pair) if pair in self.matches else None

    def _paint(self) -> None:
        self._clear_tags()
        for number, (start, end) in enumerate(self.matches):
            name = 'find-current' if number == self.index else 'find'
            self.buffer.apply_tag_by_name(name, self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end))
        total = len(self.matches)
        if not self.find_entry.get_text():
            text = ''
        elif not total:
            text = 'No results'
        elif self.index is not None:
            text = f'{self.index + 1} of {total}'
        else:
            text = f'{total} result' + ('' if total == 1 else 's')
        self.count.set_label(text)
        if text == 'No results':
            self.count.add_css_class('kodex-step-bad')
        else:
            self.count.remove_css_class('kodex-step-bad')

    def _select(self, index: int) -> None:
        start, end = self.matches[index]
        first, last = self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end)
        self.buffer.select_range(last, first)
        mark = self.buffer.create_mark(None, first, True)

        def scroll() -> bool:
            self.view.scroll_to_mark(mark, 0.1, True, 0.0, 0.35)
            self.buffer.delete_mark(mark)
            return False

        GLib.idle_add(scroll)

    def step(self, direction: int) -> None:
        """Go to the next (1) or previous (-1) match, wrapping around at the ends."""
        if not self.get_visible():
            return
        self.refresh(jump=False)
        if not self.matches:
            return
        if self.index is None:
            here = self._cursor()
            if direction > 0:
                self.index = match_from(self.matches, here)
            else:
                before = [n for n, (start, _end) in enumerate(self.matches) if start < here]
                self.index = before[-1] if before else len(self.matches) - 1
        else:
            self.index = (self.index + direction) % len(self.matches)
        self._paint()
        self._select(self.index)

    # --- replacing ----------------------------------------------------------------------------------------------

    def _replace_span(self, start: int, end: int, text: str) -> None:
        self.buffer.delete(self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end))
        self.buffer.insert(self.buffer.get_iter_at_offset(start), text)

    def replace_current(self) -> None:
        if not self.editable:
            return
        self.refresh(jump=False)
        if self.index is None:  # nothing selected yet: this press only finds the next one
            self.step(1)
            return
        start, end = self.matches[self.index]
        text = self.replace_entry.get_text()
        self.buffer.begin_user_action()
        self._replace_span(start, end, text)
        self.buffer.end_user_action()
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(start + len(text)))
        self.refresh(jump=True)

    def replace_everything(self) -> int:
        """Replace every match as one undoable step. Returns how many were replaced."""
        if not self.editable:
            return 0
        self.refresh(jump=False)
        matches, text = list(self.matches), self.replace_entry.get_text()
        if not matches:
            return 0
        self.buffer.begin_user_action()
        for start, end in reversed(matches):  # from the end, so earlier offsets stay true
            self._replace_span(start, end, text)
        self.buffer.end_user_action()
        self.refresh(jump=False)
        self.count.set_label(f'Replaced {len(matches)}')
        return len(matches)

