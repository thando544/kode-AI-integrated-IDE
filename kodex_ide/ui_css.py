"""Builds the application stylesheet from a Theme. Pure strings, no GTK, so it can be unit tested."""
from __future__ import annotations

from string import Template

from .filetypes import PALETTE, letters_color
from .themes import Theme, rgba

CODE_FONT = '"JetBrains Mono", "Fira Code", "Ubuntu Mono", "DejaVu Sans Mono", monospace'

BASE = Template("""
:root {
  --window-bg-color: $side; --window-fg-color: $fg;
  --view-bg-color: $bg; --view-fg-color: $fg;
  --headerbar-bg-color: $panel; --headerbar-fg-color: $fg; --headerbar-backdrop-color: $panel;
  --headerbar-border-color: $border;
  --card-bg-color: $panel; --card-fg-color: $fg;
  --popover-bg-color: $panel; --popover-fg-color: $fg;
  --dialog-bg-color: $panel; --dialog-fg-color: $fg;
  --sidebar-bg-color: $side; --sidebar-fg-color: $fg;
  --accent-bg-color: $accent; --accent-color: $accent; --accent-fg-color: $accent_fg;
}
.kodex-editor, .kodex-editor text, .kodex-codeblock text, .kodex-codetext, .kodex-codetext text {
  background-color: $bg; color: $fg; font-family: $font; font-size: ${size}pt; caret-color: $fg; }
.kodex-editor text selection { background-color: $sel; color: inherit; }
.kodex-gutter, .kodex-gutter text { background-color: $bg; color: $gutter; font-family: $font; font-size: ${size}pt; }
.kodex-filebar { background-color: $panel; padding: 5px 14px; border-bottom: 1px solid $border; }
.kodex-findbar { background-color: $panel; padding: 6px 14px; border-bottom: 1px solid $border; }
.kodex-chip { padding: 2px 10px; border-radius: 99px; background-color: $hl; font-size: 9pt; }
.kodex-readonly { padding: 2px 10px; border-radius: 99px; background-color: $border; font-size: 9pt; }
.kodex-empty-code { background-color: $bg; }
.kodex-side { background-color: $side; }
.kodex-workspace-toolbar { background-color: $panel; border-bottom: 1px solid $border; }
.kodex-shell-brand { min-width: 190px; }
.kodex-brand-mark { min-width: 25px; min-height: 25px; border-radius: 7px; background: $accent; color: $accent_fg; font-weight: 900; }
.kodex-shell-brand windowtitle { font-weight: 750; }
.kodex-activity-rail { background: $panel; border-right: 1px solid $border; padding: 8px 5px; min-width: 42px; }
.kodex-activity-rail button { min-width: 34px; min-height: 34px; padding: 5px; border-radius: 7px; }
.kodex-activity-rail button:hover { background-color: $hover; }
.kodex-activity-rail button:checked { background: alpha($accent, 0.20); color: $accent; }
.kodex-command-center { min-height: 34px; padding: 0 10px; background-color: $bg; color: $fg; border: 1px solid $border; border-radius: 6px; box-shadow: none; }
.kodex-command-center:hover { border-color: alpha($accent, 0.65); }
.kodex-command-label { opacity: 0.78; }
.kodex-command-shortcut { font-size: 8pt; opacity: 0.55; padding: 2px 5px; border: 1px solid $border; border-radius: 4px; }
.kodex-command-search { min-width: 280px; }
.kodex-palette-list { padding: 5px; }
.kodex-palette-list row { border-radius: 6px; }
.kodex-palette-list row:selected { background: $selrow; }
.kodex-palette-title { font-weight: 650; }
.kodex-palette-detail { font-size: 8.5pt; opacity: 0.62; }
.kodex-editor-tabs { background-color: $panel; border-bottom: 1px solid $border; }
.kodex-provider-state { font-size: 8pt; opacity: 0.65; padding: 0 5px; }
.kodex-terminal-panel { background-color: $side; border-top: 1px solid $border; }
.kodex-terminal-title { font-weight: 700; padding: 0 8px; }
.kodex-terminal-panel stackswitcher button { background: transparent; border-radius: 0; box-shadow: none; padding: 4px 9px; }
.kodex-terminal-panel stackswitcher button:checked { color: $accent; border-bottom: 2px solid $accent; }
.kodex-output text { background-color: $bg; color: $fg; font-family: $font; font-size: 9pt; }
.kodex-chat-header { background-color: $side; }
.kodex-tree-header { padding: 12px 14px 6px 14px; font-size: 8.5pt; font-weight: 800; letter-spacing: 1px; opacity: 0.65; }
.kodex-explorer { background: transparent; }
.kodex-explorer row { border-radius: 7px; margin: 1px 8px; padding: 3px 4px; }
.kodex-explorer row:hover { background-color: $hover; }
.kodex-explorer row:selected { background-color: $selrow; color: $fg; }
.kodex-folder { color: $folder; }
.kodex-badge { font-size: 7pt; font-weight: 800; border-radius: 4px; padding: 1px 3px; min-width: 24px; }
.kodex-status { background-color: $panel; border-top: 1px solid $border; padding: 3px 12px; font-size: 9pt; }
.kodex-status label { opacity: 0.85; }
.kodex-chat { background-color: $side; border-left: 1px solid $border; }
.kodex-chat-header { padding: 9px 12px 9px 14px; border-bottom: 1px solid $border; }
.kodex-chat-header dropdown { min-height: 30px; }
.kodex-brand { font-weight: 800; letter-spacing: 1px; }
.kodex-model-picker { min-height: 44px; background-color: $panel; color: $fg; border: 1px solid $border; border-radius: 9px; box-shadow: none; }
.kodex-model-picker:hover, .kodex-model-picker:active { background-color: $hover; border-color: alpha($accent, 0.6); }
.kodex-model-picker-title { font-size: 9.5pt; font-weight: 650; }
.kodex-model-section { font-size: 8pt; font-weight: 750; letter-spacing: 0.6px; opacity: 0.62; }
.kodex-model { font-size: 8.5pt; opacity: 0.6; }
.kodex-user { background-color: $accent; color: $accent_fg; border-radius: 16px 16px 4px 16px; padding: 8px 13px; }
.kodex-author { font-size: 8pt; font-weight: 700; letter-spacing: 1px; color: $accent; }
.kodex-heading { font-weight: 700; font-size: 11.5pt; margin-top: 4px; }
.kodex-step { padding: 3px 4px; font-size: 9.5pt; }
.kodex-step-detail { opacity: 0.55; font-size: 9pt; }
.kodex-step-bad { color: $bad; opacity: 1; }
.kodex-step-ok { color: $good; }
.kodex-codeblock { background-color: $bg; border-radius: 10px; border: 1px solid $border; }
.kodex-codehead { background-color: $panel; border-radius: 10px 10px 0 0; padding: 2px 6px 2px 12px; font-size: 8.5pt; }
.kodex-image-toolbar { background-color: $panel; border-bottom: 1px solid $border; }
.kodex-image-title { font-size: 9pt; }
.kodex-image-meta { font-size: 8.5pt; opacity: 0.6; }
.kodex-image-canvas { background-color: $bg; }
.kodex-approval { background-color: $panel; border-radius: 12px; border: 1px solid $warn; }
.kodex-approval-title { font-weight: 700; }
.kodex-diff, .kodex-diff text { background-color: $bg; color: $fg; font-family: $font; font-size: 9.5pt; }
.kodex-notice { background-color: $bad_bg; color: $bad; border-radius: 10px; padding: 8px 12px; }
.kodex-info { font-size: 8.5pt; opacity: 0.55; }
.kodex-input { background-color: $panel; border-radius: 12px; border: 1px solid $border; }
.kodex-input:focus-within { border-color: $accent; }
.kodex-input text { background-color: transparent; }
.kodex-composer-text, .kodex-composer-text text { background-color: transparent; color: $fg; }
.kodex-composer-footer { border-top: 1px solid $border; padding-top: 6px; }
.kodex-composer-hint { font-size: 8pt; opacity: 0.5; }
.kodex-placeholder { opacity: 0.45; }
.kodex-busy { font-size: 9pt; opacity: 0.7; }
.kodex-suggest { border-radius: 99px; padding: 5px 14px; }
.kodex-hero { font-size: 15pt; font-weight: 800; }
""")


def feedback_colors(dark: bool) -> dict[str, str]:
    return {'add': '#98c379' if dark else '#2e7d32', 'del': '#e06c75' if dark else '#c62828',
            'add_bg': rgba('#98c379', 0.14) if dark else rgba('#2e7d32', 0.12),
            'del_bg': rgba('#e06c75', 0.14) if dark else rgba('#c62828', 0.10)}


def swatch_rules() -> str:
    """Colour chips for the theme menu. They show every theme's own colours, whichever theme is active."""
    from .themes import THEMES
    rules = ['.kodex-swatch { border-radius: 99px; border: 1px solid alpha(currentColor, 0.25); }',
             '.kodex-swatch-system { background-image: linear-gradient(135deg, #1e2227 0%, #1e2227 50%, #fafafa 50%, #fafafa 100%); }']
    for theme in THEMES:
        rules.append(f'.kodex-swatch-{theme.key} {{ background-image: linear-gradient(135deg, {theme.bg} 0%, {theme.bg} 52%, {theme.accent} 52%, {theme.accent} 100%); }}')
    return '\n'.join(rules)


def badge_rules(dark: bool) -> str:
    rules = []
    for key, base in PALETTE.items():
        rules.append(f'.kodex-badge-{key} {{ background-color: {rgba(base, 0.20)}; color: {letters_color(key, dark)}; }}')
    return '\n'.join(rules)


def build_css(theme: Theme, font_pt: int) -> str:
    bad = '#e06c75' if theme.dark else '#c62828'
    values = {
        'side': theme.side, 'fg': theme.fg, 'bg': theme.bg, 'panel': theme.panel, 'accent': theme.accent, 'accent_fg': theme.accent_fg,
        'gutter': theme.gutter, 'sel': theme.sel, 'font': CODE_FONT, 'size': font_pt,
        'border': rgba(theme.fg, 0.12), 'hover': rgba(theme.fg, 0.07), 'selrow': rgba(theme.accent, 0.24),
        'hl': rgba(theme.accent, 0.26), 'folder': theme.color('type'), 'bad': bad, 'bad_bg': rgba(bad, 0.14),
        'good': '#98c379' if theme.dark else '#2e7d32', 'warn': rgba('#e5c07b' if theme.dark else '#b87b00', 0.7),
    }
    return BASE.substitute(values) + '\n' + badge_rules(theme.dark) + '\n' + swatch_rules()
