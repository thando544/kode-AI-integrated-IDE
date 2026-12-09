"""Things that can appear in the conversation: messages, step rows, approval cards, notices."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  # noqa: E402

from .steps import ICONS, describe_call, describe_result  # noqa: E402
from .ui_rich import diff_view, render_markdown  # noqa: E402


class ChatItems:
    """Mixin for ChatPanel. Needs self._add(widget)."""

    _pending_step: Gtk.Box | None = None

    def user(self, text: str) -> None:
        self._record_user(text)  # type: ignore[attr-defined]
        self._assistant_message = None
        self._assistant_text = ''
        bubble = Gtk.Label(label=text, wrap=True, xalign=0, selectable=True, max_width_chars=44, css_classes=['kodex-user'], wrap_mode=2)
        row = Gtk.Box(halign=Gtk.Align.END, hexpand=True, margin_start=24)
        row.append(bubble)
        self._add(row)

    def assistant(self, text: str) -> None:
        self._assistant_text = (
            self._assistant_text + '\n\n' + text
            if self._assistant_text else text
        )

        if self._assistant_message is None:
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            column.append(Gtk.Label(label='KODEX', xalign=0, css_classes=['kodex-author']))
            column.append(render_markdown(self._assistant_text))
            self._assistant_message = column
            self._add(column)
            return

        column = self._assistant_message
        adjustment = self.scroller.get_vadjustment()
        was_at_bottom = adjustment.get_upper() - adjustment.get_value() - adjustment.get_page_size() < 48
        body = column.get_first_child().get_next_sibling()
        if body is not None:
            column.remove(body)
        column.append(render_markdown(self._assistant_text))
        if was_at_bottom:
            for delay in (80, 300):
                GLib.timeout_add(delay, self._to_bottom)

    def step(self, name: str, args: dict) -> None:
        """A one-line activity row. The outcome is added to the same row when the tool finishes."""
        icon = Gtk.Image(icon_name=ICONS.get(name, 'emblem-system-symbolic'), pixel_size=14, css_classes=['dim-label'])
        title = Gtk.Label(label=describe_call(name, args), xalign=0, hexpand=True, ellipsize=3, css_classes=['kodex-step'])
        detail = Gtk.Label(label='', xalign=1, ellipsize=3, max_width_chars=20,
                           css_classes=['kodex-step-detail'])
        row = Gtk.Box(spacing=8, margin_start=2)
        for widget in (icon, title, detail):
            row.append(widget)
        row.detail, row.icon = detail, icon  # type: ignore[attr-defined]
        self._pending_step = row
        self._add(row)

    def step_result(self, name: str, result: dict) -> None:
        row = self._pending_step
        if row is None:
            return
        text, bad = describe_result(name, result)
        row.detail.set_label(text[:70])  # type: ignore[attr-defined]
        row.detail.add_css_class('kodex-step-bad' if bad else 'kodex-step-ok')  # type: ignore[attr-defined]
        row.icon.set_from_icon_name('dialog-error-symbolic' if bad else 'emblem-ok-symbolic')  # type: ignore[attr-defined]
        self._pending_step = None

    def info(self, text: str) -> None:
        self._add(Gtk.Label(label=text, xalign=0, wrap=True, css_classes=['kodex-info'], max_width_chars=50))

    def notice(self, text: str) -> None:
        self._add(Gtk.Label(label=text, xalign=0, wrap=True, css_classes=['kodex-notice'], max_width_chars=48))

    def approval(self, title: str, preview: str, reply: Callable[[bool], None]) -> None:
        heading = Gtk.Label(label=f'KODEX wants to: {title}', xalign=0, wrap=True, css_classes=['kodex-approval-title'],
                            margin_start=12, margin_top=10, margin_end=12)
        approve = Gtk.Button(label='Approve', css_classes=['suggested-action', 'pill'])
        decline = Gtk.Button(label='Decline', css_classes=['pill'])
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END, margin_end=12, margin_bottom=10, margin_top=2)
        row.append(decline)
        row.append(approve)

        def decide(allowed: bool) -> None:
            approve.set_sensitive(False)
            decline.set_sensitive(False)
            heading.set_label(f'{"Approved" if allowed else "Declined"}: {title}')
            reply(allowed)

        approve.connect('clicked', lambda *_: decide(True))
        decline.connect('clicked', lambda *_: decide(False))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=['kodex-approval'])
        body = Gtk.Box(margin_start=10, margin_end=10)
        body.append(diff_view(preview))
        body.get_first_child().set_hexpand(True)
        for widget in (heading, body, row):
            card.append(widget)
        self._add(card)
