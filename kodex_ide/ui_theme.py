"""Applies the chosen theme to the whole window and tells widgets to recolour when it changes."""
from __future__ import annotations

import sys
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from .settings import Settings  # noqa: E402
from .themes import SYSTEM, Theme, resolve  # noqa: E402
from .ui_css import build_css, feedback_colors  # noqa: E402

_provider: Gtk.CssProvider | None = None
_settings: Settings | None = None
_listeners: list[Callable[[], None]] = []
_current: Theme | None = None


def on_change(callback: Callable[[], None]) -> None:
    _listeners.append(callback)


def off_change(callback: Callable[[], None]) -> None:
    """Stop notifying a widget that has been closed, so tabs do not pile up listeners."""
    if callback in _listeners:
        _listeners.remove(callback)


def system_is_dark() -> bool:
    return Adw.StyleManager.get_default().get_dark()


def current() -> Theme:
    return _current or resolve(SYSTEM, system_is_dark())


def mode() -> str:
    return 'dark' if current().dark else 'light'


def syntax_colors() -> dict[str, str]:
    from .highlight import KINDS
    theme = current()
    return {kind: theme.color(kind) for kind in KINDS}


def surface() -> dict[str, str]:
    """Colours the rich widgets need. Kept under the old names so existing widgets keep working."""
    theme = current()
    return {'bg': theme.bg, 'fg': theme.fg, 'gutter': theme.gutter, 'bar': theme.panel,
            'hl': build_hl(theme), **feedback_colors(theme.dark)}


def build_hl(theme: Theme) -> str:
    from .themes import rgba
    return rgba(theme.accent, 0.26)


def font_size() -> int:
    return int(_settings.get('font_size')) if _settings else 11


def _apply() -> None:
    """Rebuild the stylesheet and force libadwaita's own light/dark base to match the chosen theme."""
    global _current
    assert _settings is not None and _provider is not None
    _current = resolve(str(_settings.get('theme')), system_is_dark())
    manager = Adw.StyleManager.get_default()
    key = str(_settings.get('theme'))
    if key == SYSTEM:
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
    else:
        manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK if _current.dark else Adw.ColorScheme.FORCE_LIGHT)
    _provider.load_from_string(build_css(_current, font_size()))
    for callback in list(_listeners):
        callback()


def install(settings: Settings | None = None) -> None:
    """Load the stylesheet once. Safe to call again."""
    global _provider, _settings
    if _provider is not None:
        return
    _settings = settings or Settings()
    _provider = Gtk.CssProvider()
    _provider.connect('parsing-error', lambda _p, section, error: print(f'CSS: {error.message} at line {section.get_start_location().lines + 1}', file=sys.stderr))
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), _provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    _apply()
    Adw.StyleManager.get_default().connect('notify::dark', lambda *_: _apply() if _settings.get('theme') == SYSTEM else None)


def set_theme(key: str) -> None:
    assert _settings is not None
    _settings.set('theme', key)
    _apply()


def set_font_size(points: int) -> None:
    assert _settings is not None
    _settings.set('font_size', points)
    _apply()
