"""Rich widgets for the chat: rendered Markdown, highlighted code blocks and coloured diffs."""
from __future__ import annotations

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gtk  # noqa: E402

from . import ui_theme  # noqa: E402
from .languages_more import language_for  # noqa: E402
from .markdown import highlighted_markup, inline_markup, parse_blocks  # noqa: E402

CHAT_WIDTH_CHARS = 52


def code_label(text: str, lang_name: str) -> Gtk.Label:
    """Code as a selectable label. Unlike a TextView, a label always reports its true height, so it can never be squashed."""
    label = Gtk.Label(xalign=0, yalign=0, selectable=True, use_markup=True, css_classes=['kodex-codetext'],
                      margin_start=12, margin_end=12, margin_top=8, margin_bottom=10)
    label.set_markup(highlighted_markup(text, language_for(lang_name), ui_theme.syntax_colors()))
    return label


def code_block(text: str, lang_name: str) -> Gtk.Widget:
    """A framed code block with a language label and a Copy button."""
    label = Gtk.Label(label=(language_for(lang_name).name if language_for(lang_name) else (lang_name or 'code')), xalign=0, hexpand=True)
    copy = Gtk.Button(icon_name='edit-copy-symbolic', css_classes=['flat'], tooltip_text='Copy')

    def do_copy(_button: Gtk.Button) -> None:
        Gdk.Display.get_default().get_clipboard().set(text)
        copy.set_icon_name('emblem-ok-symbolic')

    copy.connect('clicked', do_copy)
    head = Gtk.Box(css_classes=['kodex-codehead'])
    head.append(label)
    head.append(copy)
    scroller = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
    scroller.set_child(code_label(text, lang_name))
    frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-codeblock'], margin_top=4, margin_bottom=4)
    frame.append(head)
    frame.append(scroller)
    return frame


def _text_label(markup: str, css: list[str] | None = None, margin_start: int = 0) -> Gtk.Label:
    label = Gtk.Label(wrap=True, wrap_mode=Gtk.WrapMode.WORD, xalign=0, hexpand=True,
                      selectable=True, use_markup=True, max_width_chars=CHAT_WIDTH_CHARS,
                      css_classes=css or [], margin_start=margin_start)
    label.set_markup(markup)
    return label


def render_markdown(text: str) -> Gtk.Widget:
    """Turn a model reply into tidy widgets. Text is escaped, so a reply cannot inject markup."""
    column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    code_color = '#e5c07b' if ui_theme.mode() == 'dark' else '#9a6700'
    for block in parse_blocks(text):
        if block.kind == 'code':
            column.append(code_block(block.text, block.lang))
        elif block.kind == 'heading':
            column.append(_text_label(inline_markup(block.text, code_color), ['kodex-heading']))
        elif block.kind in ('bullet', 'numbered'):
            row = Gtk.Box(spacing=8, margin_start=4)
            marker = Gtk.Label(label='•' if block.kind == 'bullet' else block.marker, xalign=1, yalign=0, width_chars=2, css_classes=['dim-label'])
            row.append(marker)
            row.append(_text_label(inline_markup(block.text, code_color)))
            column.append(row)
        else:
            column.append(_text_label(inline_markup(block.text, code_color)))
    return column


def diff_view(preview: str) -> Gtk.Widget:
    """Show a unified diff with added and removed lines coloured. Other previews are shown as plain code."""
    buffer = Gtk.TextBuffer()
    buffer.set_text(preview[:8000])
    palette = ui_theme.surface()
    table = buffer.get_tag_table()
    for name, fg, bg in (('add', palette['add'], palette['add_bg']), ('del', palette['del'], palette['del_bg']), ('meta', palette['gutter'], None)):
        tag = Gtk.TextTag(name=name, foreground=fg)
        if bg:
            tag.set_property('paragraph-background', bg)
        table.add(tag)
    for index in range(buffer.get_line_count()):
        start = buffer.get_iter_at_line(index)
        start = start[1] if isinstance(start, tuple) else start
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        line = buffer.get_text(start, end, False)
        if line.startswith('+++') or line.startswith('---') or line.startswith('@@'):
            buffer.apply_tag_by_name('meta', start, end)
        elif line.startswith('+'):
            buffer.apply_tag_by_name('add', start, end)
        elif line.startswith('-'):
            buffer.apply_tag_by_name('del', start, end)
    view = Gtk.TextView(buffer=buffer, editable=False, cursor_visible=False, monospace=True, left_margin=10, right_margin=10,
                        top_margin=8, bottom_margin=8, css_classes=['kodex-diff'])
    # propagate_natural_height does not size a TextView to its text, so the height is set from the line count.
    height = min(max(buffer.get_line_count() * 15 + 22, 56), 280)
    scroller = Gtk.ScrolledWindow(min_content_height=height, max_content_height=280, vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
    scroller.set_child(view)
    scroller.add_css_class('kodex-diff')
    return scroller
