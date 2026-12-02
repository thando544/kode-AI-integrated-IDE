"""The appearance menu: theme list with colour swatches and font-size buttons."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gtk  # noqa: E402

from .settings import FONT_MAX, FONT_MIN  # noqa: E402
from .themes import SYSTEM, THEMES  # noqa: E402


class AppearanceMenu(Gtk.MenuButton):
    def __init__(self, on_theme: Callable[[str], None], on_font: Callable[[int], None]):
        super().__init__(icon_name='applications-graphics-symbolic', tooltip_text='Theme and text size', css_classes=['flat'])
        self.on_theme, self.on_font = on_theme, on_font
        self.checks: dict[str, Gtk.Image] = {}
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        column.append(Gtk.Label(label='THEME', xalign=0, css_classes=['kodex-tree-header'], margin_start=0))
        column.append(self._row(SYSTEM, 'Match system', None))
        for theme in THEMES:
            column.append(self._row(theme.key, theme.label, theme.key))
        column.append(Gtk.Separator(margin_top=6, margin_bottom=6))
        column.append(self._font_row())
        scroller = Gtk.ScrolledWindow(min_content_width=260, max_content_height=520, propagate_natural_height=True,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(column)
        popover = Gtk.Popover(child=scroller)
        self.set_popover(popover)

    def _row(self, key: str, label: str, swatch: str | None) -> Gtk.Button:
        content = Gtk.Box(spacing=10)
        swatch_box = Gtk.Box(css_classes=['kodex-swatch', f'kodex-swatch-{swatch}' if swatch else 'kodex-swatch-system'])
        swatch_box.set_size_request(22, 22)
        check = Gtk.Image(icon_name='emblem-ok-symbolic', opacity=0)
        self.checks[key] = check
        text = Gtk.Label(label=label, xalign=0, hexpand=True)
        for widget in (swatch_box, text, check):
            content.append(widget)
        button = Gtk.Button(child=content, css_classes=['flat'])
        button.connect('clicked', lambda *_: self.on_theme(key))
        return button

    def _font_row(self) -> Gtk.Box:
        row = Gtk.Box(spacing=8, margin_start=6, margin_end=6)
        row.append(Gtk.Label(label='Text size', xalign=0, hexpand=True))
        smaller = Gtk.Button(icon_name='list-remove-symbolic', css_classes=['flat'], tooltip_text='Smaller (Ctrl+-)')
        larger = Gtk.Button(icon_name='list-add-symbolic', css_classes=['flat'], tooltip_text='Larger (Ctrl++)')
        self.size_label = Gtk.Label(label='')
        smaller.connect('clicked', lambda *_: self.on_font(-1))
        larger.connect('clicked', lambda *_: self.on_font(+1))
        for widget in (smaller, self.size_label, larger):
            row.append(widget)
        return row

    def show(self, theme_key: str, points: int) -> None:
        for key, check in self.checks.items():
            check.set_opacity(1 if key == theme_key else 0)
        self.size_label.set_label(f'{points} pt')


FONT_RANGE = (FONT_MIN, FONT_MAX)
