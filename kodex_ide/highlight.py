"""Dependency-free syntax tokenizer. Returns (start, end, kind) spans; the GTK layer colours them."""
from __future__ import annotations

import re
from functools import lru_cache

from .languages import Lang

__all__ = ['KINDS', 'tokenize']

MAX_CHARS = 400_000
KINDS = ('comment', 'string', 'number', 'keyword', 'type', 'function', 'builtin', 'decorator', 'preproc', 'constant')

_NUMBER = r'(?<![\w.])(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)[uUlLfFdDmM]?'


@lru_cache(maxsize=None)
def _pattern(lang: Lang) -> re.Pattern[str]:
    groups: list[str] = []
    comments: list[str] = []
    if lang.block:
        opener, closer = (re.escape(part) for part in lang.block)
        comments.append(rf'{opener}[\s\S]*?(?:{closer}|\Z)')
    comments += [rf'{re.escape(prefix)}[^\n]*' for prefix in lang.line]
    if comments:
        groups.append('(?P<comment>' + '|'.join(comments) + ')')
    strings: list[str] = []
    if lang.triple:
        strings += [r'"""[\s\S]*?(?:"""|\Z)', r"'''[\s\S]*?(?:'''|\Z)"]
    if lang.double:
        strings.append(r'"(?:\\.|[^"\\\n])*"?')
    if lang.single:
        strings.append(r"'(?:\\.|[^'\\\n])*'?")
    if lang.backtick:
        strings.append(r'`(?:\\.|[^`\\])*`?')
    if strings:
        groups.append('(?P<string>' + '|'.join(strings) + ')')
    if lang.preproc:
        groups.append(r'(?P<preproc>^[ \t]*#[ \t]*[A-Za-z_]\w*[^\n]*)')
    if lang.decorators:
        groups.append(r'(?P<decorator>@[A-Za-z_][\w.]*)')
    if lang.tags:
        groups.append(r'(?P<tag></?[A-Za-z][\w:-]*)')
    groups.append(f'(?P<number>{_NUMBER})')
    groups.append(r'(?P<word>[A-Za-z_$][\w$]*)')
    return re.compile('|'.join(groups), re.M)


def tokenize(text: str, lang: Lang | None) -> list[tuple[int, int, str]]:
    """Coloured spans for text. Plain words are omitted. Very large files are left uncoloured."""
    if lang is None or len(text) > MAX_CHARS:
        return []
    spans: list[tuple[int, int, str]] = []
    for match in _pattern(lang).finditer(text):
        group = match.lastgroup
        if group == 'word':
            word = match.group()
            probe = word.lower() if lang.ci else word
            if probe in lang.keywords:
                kind = 'keyword'
            elif word in lang.constants:
                kind = 'constant'
            elif word in lang.builtins:
                kind = 'builtin'
            elif text.startswith('(', match.end()):
                kind = 'function'
            elif len(word) > 1 and word.isupper():
                kind = 'constant'
            elif lang.types and len(word) > 1 and word[0].isupper():
                kind = 'type'
            else:
                continue
        elif group == 'tag':
            kind = 'keyword'
        else:
            kind = group or ''
        spans.append((match.start(), match.end(), kind))
    return spans
