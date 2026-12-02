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
        super().__init__(spacing=8, margin_start=12, margin_end=12, margin_bottom=12, margin_top=4)
        self.on_send, self.on_stop = on_send, on_stop
        self.entry = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=9, bottom_margin=9, left_margin=12, right_margin=12)
        scroll = Gtk.ScrolledWindow(min_content_height=44, max_content_height=150, propagate_natural_height=True,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(self.entry)
        self.entry.set_tooltip_text(HINT)
        self.placeholder = Gtk.Label(label=PLACEHOLDER, xalign=0, margin_start=14, margin_top=10, valign=Gtk.Align.START,
                                     halign=Gtk.Align.START, css_classes=['kodex-placeholder'], can_target=False)
        overlay = Gtk.Overlay(css_classes=['kodex-input'], hexpand=True)
        overlay.set_child(scroll)
        overlay.add_overlay(self.placeholder)
        self.entry.get_buffer().connect('changed', lambda buffer: self.placeholder.set_visible(buffer.get_char_count() == 0))
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key)
        self.entry.add_controller(keys)
        self.send_button = Gtk.Button(icon_name='go-next-symbolic', css_classes=['suggested-action', 'circular'], tooltip_text='Send',
                                      valign=Gtk.Align.END)
        self.stop_button = Gtk.Button(icon_name='media-playback-stop-symbolic', css_classes=['destructive-action', 'circular'],
                                      tooltip_text='Stop', valign=Gtk.Align.END, visible=False)
        self.send_button.connect('clicked', lambda *_: self.submit())
        self.stop_button.connect('clicked', lambda *_: self.on_stop())
        for widget in (overlay, self.send_button, self.stop_button):
            self.append(widget)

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
