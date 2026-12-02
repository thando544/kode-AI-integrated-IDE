"""Widgets that make up one code tab: the top bar, the text view with its line-number gutter."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gtk  # noqa: E402


@dataclass
class Parts:
    path_label: Gtk.Label
    chip: Gtk.Label
    note: Gtk.Label
    reload_button: Gtk.Button
    bar: Gtk.Box
    buffer: Gtk.TextBuffer
    gutter_buffer: Gtk.TextBuffer
    view: Gtk.TextView
    gutter: Gtk.TextView
    scroller: Gtk.ScrolledWindow
    body: Gtk.Box


def build(path_text: str, editable: bool, on_reload: Callable[[], None]) -> Parts:
    path_label = Gtk.Label(label=path_text, xalign=0, hexpand=True, ellipsize=3, css_classes=['kodex-info'])
    chip = Gtk.Label(css_classes=['kodex-chip'], visible=False)
    note = Gtk.Label(css_classes=['kodex-readonly'], visible=False)
    reload_button = Gtk.Button(label='Reload from disk', css_classes=['flat'], visible=False)
    reload_button.connect('clicked', lambda *_: on_reload())
    bar = Gtk.Box(spacing=8, css_classes=['kodex-filebar'])
    for widget in (path_label, reload_button, note, chip):
        bar.append(widget)

    buffer, gutter_buffer = Gtk.TextBuffer(), Gtk.TextBuffer()
    view = Gtk.TextView(buffer=buffer, editable=editable, cursor_visible=editable, monospace=True,
                        left_margin=12, right_margin=12, top_margin=8, bottom_margin=40, css_classes=['kodex-editor'])
    gutter = Gtk.TextView(buffer=gutter_buffer, editable=False, cursor_visible=False, can_focus=False, monospace=True,
                          left_margin=14, right_margin=6, top_margin=8, bottom_margin=40, css_classes=['kodex-gutter'])
    gutter.set_justification(Gtk.Justification.RIGHT)
    scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
    scroller.set_child(view)
    gutter_scroll = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.EXTERNAL, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                       vadjustment=scroller.get_vadjustment())
    gutter_scroll.set_child(gutter)
    body = Gtk.Box(vexpand=True)
    body.append(gutter_scroll)
    body.append(scroller)
    return Parts(path_label, chip, note, reload_button, bar, buffer, gutter_buffer, view, gutter, scroller, body)
