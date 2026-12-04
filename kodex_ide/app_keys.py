"""Window-wide keyboard shortcuts."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gtk  # noqa: E402

# accelerator -> description (also used by the help text)
SHORTCUTS = {
    '<Control>s': 'Save', '<Control><Shift>s': 'Save all', '<Control>w': 'Close tab', '<Control>o': 'Open folder',
    '<Control>equal': 'Larger text', '<Control>plus': 'Larger text', '<Control>minus': 'Smaller text', '<Control>0': 'Reset text size',
    '<Control>slash': 'Comment / uncomment lines', '<Control>k': 'Focus KODEX', '<Control>b': 'Show or hide the explorer',
    '<Control>f': 'Find in file', '<Control>h': 'Find and replace', 'F3': 'Next match', '<Shift>F3': 'Previous match',
    '<Control>g': 'Go to line', '<Control>p': 'Quick open file',
    '<Control><Shift>p': 'Open command palette', '<Control><Shift>t': 'Show or hide terminal',
    '<Control><Shift>b': 'Show or hide assistant',
}


def install(window: Gtk.Widget, handlers: dict[str, Callable[[], None]]) -> None:
    """handlers maps accelerators from SHORTCUTS to what they do. Anything not listed is ignored."""
    controller = Gtk.ShortcutController()
    controller.set_scope(Gtk.ShortcutScope.GLOBAL)
    for accelerator, action in handlers.items():
        trigger = Gtk.ShortcutTrigger.parse_string(accelerator)
        if trigger is None:
            raise ValueError(f'Bad shortcut: {accelerator}')
        controller.add_shortcut(Gtk.Shortcut.new(trigger, Gtk.CallbackAction.new(lambda _w, _a, fn=action: (fn(), True)[1])))
    window.add_controller(controller)
