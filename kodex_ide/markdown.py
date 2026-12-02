"""A small Markdown reader for model replies. Produces blocks; the GTK layer decides how to draw them.

Supported: fenced code, headings, bullet and numbered lists, **bold**, *italic*, `inline code`.
Everything else is plain paragraph text. Text is never treated as markup by the UI (it is escaped).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from xml.sax.saxutils import escape

from .highlight import tokenize
from .languages import Lang


@dataclass(frozen=True)
class Block:
    kind: str          # 'paragraph', 'heading', 'bullet', 'numbered', 'code'
    text: str
    lang: str = ''
    marker: str = ''   # the "1." for numbered items


_FENCE = re.compile(r'^\s*```\s*([\w+#.-]*)\s*$')
_HEADING = re.compile(r'^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$')
_BULLET = re.compile(r'^\s*[-*+]\s+(.*)$')
_NUMBER = re.compile(r'^\s*(\d{1,3})[.)]\s+(.*)$')


def parse_blocks(text: str) -> list[Block]:
    blocks: list[Block] = []
    paragraph: list[str] = []
    lines = text.replace('\r\n', '\n').split('\n')
    index = 0

    def flush() -> None:
        if paragraph:
            blocks.append(Block('paragraph', ' '.join(part.strip() for part in paragraph)))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        fence = _FENCE.match(line)
        if fence:
            flush()
            body: list[str] = []
            index += 1
            while index < len(lines) and not _FENCE.match(lines[index]):
                body.append(lines[index])
                index += 1
            blocks.append(Block('code', '\n'.join(body), lang=fence.group(1)))
            index += 1  # skip the closing fence; an unclosed fence runs to the end
            continue
        heading, bullet, number = _HEADING.match(line), _BULLET.match(line), _NUMBER.match(line)
        if heading:
            flush()
            blocks.append(Block('heading', heading.group(1)))
        elif bullet:
            flush()
            blocks.append(Block('bullet', bullet.group(1)))
        elif number:
            flush()
            blocks.append(Block('numbered', number.group(2), marker=f'{number.group(1)}.'))
        elif not line.strip():
            flush()
        else:
            paragraph.append(line)
        index += 1
    flush()
    return blocks


def highlighted_markup(text: str, lang: Lang | None, colors: dict[str, str]) -> str:
    """Pango markup for a block of code, coloured by token kind. Everything is escaped, so code can never act as markup."""
    pieces: list[str] = []
    position = 0
    for start, end, kind in tokenize(text, lang):
        pieces.append(escape(text[position:start]))
        style = ' style="italic"' if kind == 'comment' else ''
        pieces.append(f'<span foreground="{colors[kind]}"{style}>{escape(text[start:end])}</span>')
        position = end
    pieces.append(escape(text[position:]))
    return ''.join(pieces)


_INLINE = re.compile(r'`([^`\n]+)`|\*\*([^*\n]+)\*\*|(?<![\w*])\*([^*\s][^*\n]*?)\*(?![\w*])')


def inline_markup(text: str, code_color: str = '#c4a000') -> str:
    """Pango markup for one line of text. All user text is escaped first."""
    out: list[str] = []
    position = 0
    for match in _INLINE.finditer(text):
        out.append(escape(text[position:match.start()]))
        code, bold, italic = match.groups()
        if code is not None:
            out.append(f'<span font_family="monospace" foreground="{code_color}">{escape(code)}</span>')
        elif bold is not None:
            out.append(f'<b>{escape(bold)}</b>')
        else:
            out.append(f'<i>{escape(italic)}</i>')
        position = match.end()
    out.append(escape(text[position:]))
    return ''.join(out)
