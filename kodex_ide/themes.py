"""Colour themes as plain data (no GUI). The GUI layer turns these into CSS and text-tag colours."""
from __future__ import annotations

from dataclasses import dataclass

from .highlight import KINDS


@dataclass(frozen=True)
class Theme:
    key: str
    label: str
    dark: bool
    bg: str        # editor background
    fg: str        # editor text
    gutter: str    # line numbers
    panel: str     # bars: file bar, code headers, status bar
    side: str      # sidebar and chat background
    sel: str       # selected text
    line: str      # current line
    accent: str    # buttons, links, user bubble
    accent_fg: str  # text on the accent colour
    syntax: tuple[str, ...]  # colours in highlight.KINDS order

    def color(self, kind: str) -> str:
        return self.syntax[KINDS.index(kind)]


def _t(key: str, label: str, dark: bool, bg: str, fg: str, gutter: str, panel: str, side: str, sel: str, line: str,
       accent: str, accent_fg: str, syntax: str) -> Theme:
    colors = tuple(syntax.split())
    if len(colors) != len(KINDS):
        raise ValueError(f'theme {key}: expected {len(KINDS)} syntax colours, got {len(colors)}')
    return Theme(key, label, dark, bg, fg, gutter, panel, side, sel, line, accent, accent_fg, colors)


# Syntax order: comment string number keyword type function builtin decorator preproc constant
THEMES: tuple[Theme, ...] = (
    _t('kodex-dark', 'KODEX Dark', True, '#1e2227', '#c8ccd4', '#4f5666', '#252a31', '#1a1e23', '#3a4252', '#262b33', '#e8590c', '#ffffff',
       '#7f848e #98c379 #d19a66 #c678dd #e5c07b #61afef #56b6c2 #e5c07b #e06c75 #d19a66'),
    _t('kodex-light', 'KODEX Light', False, '#fafafa', '#383a42', '#a0a1a7', '#f0f0f1', '#f3f3f4', '#d7e3f4', '#f1f1f3', '#d9480f', '#ffffff',
       '#8a8c93 #3f8f3a #a05a00 #a626a4 #b87b00 #2f6ee0 #0a7fa8 #b87b00 #d13b30 #a05a00'),
    _t('dracula', 'Dracula', True, '#282a36', '#f8f8f2', '#6272a4', '#21222c', '#21222c', '#44475a', '#2f3141', '#bd93f9', '#282a36',
       '#6272a4 #f1fa8c #bd93f9 #ff79c6 #8be9fd #50fa7b #8be9fd #50fa7b #ff79c6 #bd93f9'),
    _t('nord', 'Nord', True, '#2e3440', '#d8dee9', '#616e88', '#3b4252', '#292e39', '#434c5e', '#333a47', '#88c0d0', '#2e3440',
       '#6b7894 #a3be8c #b48ead #81a1c1 #8fbcbb #88c0d0 #81a1c1 #d08770 #5e81ac #b48ead'),
    _t('monokai', 'Monokai', True, '#272822', '#f8f8f2', '#75715e', '#1e1f1c', '#1e1f1c', '#49483e', '#2f302a', '#a6e22e', '#272822',
       '#8a8670 #e6db74 #ae81ff #f92672 #66d9ef #a6e22e #66d9ef #a6e22e #f92672 #ae81ff'),
    _t('solarized-dark', 'Solarized Dark', True, '#002b36', '#93a1a1', '#586e75', '#073642', '#00252e', '#0a4452', '#06323d', '#268bd2', '#fdf6e3',
       '#657b83 #2aa198 #d33682 #859900 #b58900 #268bd2 #cb4b16 #b58900 #cb4b16 #6c71c4'),
    _t('solarized-light', 'Solarized Light', False, '#fdf6e3', '#586e75', '#93a1a1', '#eee8d5', '#f5eed9', '#e4ddc4', '#f3ecd6', '#268bd2', '#fdf6e3',
       '#8a9a9b #1f8a82 #d33682 #6f8000 #9a7400 #1f78bd #cb4b16 #9a7400 #cb4b16 #6c71c4'),
    _t('github-light', 'GitHub Light', False, '#ffffff', '#24292f', '#8c959f', '#f6f8fa', '#f6f8fa', '#b6d6ff', '#f6f8fa', '#0969da', '#ffffff',
       '#6e7781 #0a3069 #0550ae #cf222e #953800 #8250df #0550ae #8250df #cf222e #0550ae'),
    _t('tokyo-night', 'Tokyo Night', True, '#1a1b26', '#c0caf5', '#4a5273', '#16161e', '#16161e', '#33467c', '#202233', '#7aa2f7', '#1a1b26',
       '#565f89 #9ece6a #ff9e64 #bb9af7 #2ac3de #7aa2f7 #7dcfff #e0af68 #f7768e #ff9e64'),
    _t('gruvbox-dark', 'Gruvbox Dark', True, '#282828', '#ebdbb2', '#7c6f64', '#1d2021', '#1d2021', '#504945', '#32302f', '#fe8019', '#282828',
       '#928374 #b8bb26 #d3869b #fb4934 #fabd2f #8ec07c #83a598 #fe8019 #fe8019 #d3869b'),
)
BY_KEY = {theme.key: theme for theme in THEMES}
SYSTEM = 'system'
DEFAULT_DARK, DEFAULT_LIGHT = BY_KEY['kodex-dark'], BY_KEY['kodex-light']


def resolve(key: str, system_is_dark: bool) -> Theme:
    """The theme to use. 'system' (or an unknown key) follows the desktop's dark/light setting."""
    if key in BY_KEY:
        return BY_KEY[key]
    return DEFAULT_DARK if system_is_dark else DEFAULT_LIGHT


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def rgba(color: str, alpha: float) -> str:
    red, green, blue = _rgb(color)
    return f'rgba({red}, {green}, {blue}, {alpha:g})'


def luminance(color: str) -> float:
    def channel(value: int) -> float:
        v = value / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(part) for part in _rgb(color))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    """WCAG contrast ratio, 1 (identical) to 21 (black on white)."""
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)
