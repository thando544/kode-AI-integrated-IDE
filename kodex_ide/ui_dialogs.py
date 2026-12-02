"""One helper for yes/no/maybe questions, so every prompt looks and behaves the same."""
from __future__ import annotations
from typing import Callable
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, GLib, Gtk  # noqa: E402

APPEARANCE = {'destructive': Adw.ResponseAppearance.DESTRUCTIVE, 'suggested': Adw.ResponseAppearance.SUGGESTED}


def ask(parent: Gtk.Widget | None, heading: str, body: str, choices: list[tuple[str, str, str | None]],
        default: str, cancel: str, answer: Callable[[str], None]) -> None:
    """Show a dialog. choices are (id, label, 'destructive' | 'suggested' | None). answer() gets the chosen id; closing it gives `cancel`."""
    dialog = Adw.AlertDialog.new(heading, body)
    for response, label, appearance in choices:
        dialog.add_response(response, label)
        if appearance:
            dialog.set_response_appearance(response, APPEARANCE[appearance])
    dialog.set_default_response(default)
    dialog.set_close_response(cancel)

    def done(source: Adw.AlertDialog, result) -> None:
        try:
            chosen = source.choose_finish(result)
        except GLib.Error:
            chosen = cancel
        answer(chosen)

    dialog.choose(parent, None, done)
