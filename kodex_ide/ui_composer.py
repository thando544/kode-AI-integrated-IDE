"""The message box at the bottom of the chat: growing text area, placeholder, Send and Stop."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gtk  # noqa: E402

PLACEHOLDER = 'Ask KODEX about this project…'
HINT = 'Enter to send · Shift+Enter for a new line'


class Composer(Gtk.Box):
    def __init__(self, on_send: Callable[[str], None], on_stop: Callable[[], None]):
        super().__init__(margin_start=12, margin_end=12, margin_bottom=12, margin_top=4)
        self.on_send, self.on_stop = on_send, on_stop
        self.entry = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=6,
            left_margin=12, right_margin=12, css_classes=['kodex-composer-text'],
        )
        scroll = Gtk.ScrolledWindow(
            min_content_height=52, max_content_height=150, propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER, vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
        )
        scroll.set_child(self.entry)
        self.entry.set_tooltip_text(HINT)
        self.placeholder = Gtk.Label(
            label=PLACEHOLDER, xalign=0, wrap=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            margin_start=14, margin_end=12, margin_top=9, valign=Gtk.Align.START,
            halign=Gtk.Align.FILL, hexpand=True, css_classes=['kodex-placeholder'], can_target=False,
        )
        overlay = Gtk.Overlay(hexpand=True)
        overlay.set_child(scroll)
        overlay.add_overlay(self.placeholder)
        self.entry.get_buffer().connect('changed', lambda buffer: self.placeholder.set_visible(buffer.get_char_count() == 0))
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key)
        self.entry.add_controller(keys)
        self.send_button = Gtk.Button(label='Send', css_classes=['suggested-action', 'pill'],
                                      tooltip_text='Send message')
        self.stop_button = Gtk.Button(label='Stop', css_classes=['destructive-action', 'pill'],
                                      tooltip_text='Stop response', visible=False)
        self.send_button.connect('clicked', lambda *_: self.submit())
        self.stop_button.connect('clicked', lambda *_: self.on_stop())
        footer = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_bottom=8,
                         css_classes=['kodex-composer-footer'])
        hint = Gtk.Label(label='Enter to send · Shift+Enter for newline', xalign=0,
                         hexpand=True, ellipsize=3, css_classes=['kodex-composer-hint'])
        footer.append(hint)
        footer.append(self.send_button)
        footer.append(self.stop_button)
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-input'], hexpand=True)
        self.card.append(overlay)
        self.card.append(footer)
        self.append(self.card)

    def _key(self, _controller, keyval: int, _code: int, state: int) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            self.submit()
            return True
        return False

    def submit(self) -> None:
        buffer = self.entry.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip()
        if text and self.send_button.get_visible():
            buffer.set_text('')
            self.on_send(text)

    def set_busy(self, busy: bool) -> None:
        self.send_button.set_visible(not busy)
        self.stop_button.set_visible(busy)
