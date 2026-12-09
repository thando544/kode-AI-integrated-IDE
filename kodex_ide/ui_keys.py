"""Keyboard behaviour for the editor: auto-indent on Enter, Tab / Shift+Tab, Ctrl+/ to comment."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gtk  # noqa: E402

from .editing import dedent_lines, indent_after_newline, indent_lines, tab_insert, toggle_comment  # noqa: E402


def as_iter(result):
    """GTK4 line lookups return (found, iter) in some bindings and a bare iter in others."""
    if hasattr(result, 'iter'):
        return result.iter
    return result[1] if isinstance(result, tuple) else result


class EditKeys:
    """Mixin for CodeView. Needs self.buffer, self.view, self.editable and self.language_name."""

    buffer: Gtk.TextBuffer
    view: Gtk.TextView
    editable: bool
    language_name: str | None

    def attach_keys(self) -> None:
        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # run before the TextView's own handling
        controller.connect('key-pressed', self._key)
        self.view.add_controller(controller)

    def _key(self, _controller, keyval: int, _code: int, state: int) -> bool:
        if not self.editable:
            return False
        mods = state & Gtk.accelerator_get_default_mod_mask()
        if mods & Gdk.ModifierType.CONTROL_MASK:
            if keyval == Gdk.KEY_slash:
                self._edit_lines(lambda lines: toggle_comment(lines, self.language_name))
                return True
            return False
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._newline()
            return True
        if keyval == Gdk.KEY_ISO_Left_Tab:
            self._edit_lines(dedent_lines)
            return True
        if keyval == Gdk.KEY_Tab:
            self._tab()
            return True
        return False

    def _newline(self) -> None:
        buf = self.buffer
        buf.begin_user_action()
        buf.delete_selection(True, True)
        cursor = buf.get_iter_at_mark(buf.get_insert())
        start = cursor.copy()
        start.set_line_offset(0)
        buf.insert_at_cursor('\n' + indent_after_newline(buf.get_text(start, cursor, False)))
        buf.end_user_action()
        self.view.scroll_mark_onscreen(buf.get_insert())

    def _tab(self) -> None:
        bounds = self.buffer.get_selection_bounds()
        if bounds and bounds[0].get_line() != bounds[1].get_line():
            self._edit_lines(indent_lines)
            return
        buf = self.buffer
        buf.begin_user_action()
        buf.delete_selection(True, True)
        column = buf.get_iter_at_mark(buf.get_insert()).get_line_offset()
        buf.insert_at_cursor(tab_insert(column))
        buf.end_user_action()

    def _edit_lines(self, change: Callable[[list[str]], list[str]]) -> None:
        """Apply change() to the selected lines (or the cursor's line) as one undoable step."""
        buf = self.buffer
        bounds = buf.get_selection_bounds()
        start, end = bounds if bounds else (buf.get_iter_at_mark(buf.get_insert()),) * 2
        first, last = start.get_line(), end.get_line()
        if bounds and end.get_line_offset() == 0 and last > first:
            last -= 1
        column = None if bounds else start.get_line_offset()
        begin = as_iter(buf.get_iter_at_line(first))
        finish = as_iter(buf.get_iter_at_line(last))
        if not finish.ends_line():
            finish.forward_to_line_end()
        old = buf.get_text(begin, finish, False).split('\n')
        new = change(old)
        if new == old:
            return
        buf.begin_user_action()
        buf.delete(begin, finish)
        buf.insert(begin, '\n'.join(new))
        buf.end_user_action()
        top = as_iter(buf.get_iter_at_line(first))
        if bounds:
            bottom = as_iter(buf.get_iter_at_line(first + len(new) - 1))
            if not bottom.ends_line():
                bottom.forward_to_line_end()
            buf.select_range(top, bottom)
        else:
            wanted = max(0, column + len(new[0]) - len(old[0]))
            top.forward_chars(min(wanted, top.get_chars_in_line() - 1 if top.get_chars_in_line() else 0))
            buf.place_cursor(top)
