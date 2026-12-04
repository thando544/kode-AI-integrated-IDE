"""Searching, without any GUI: find and replace inside one text, go-to-line parsing, and ranking files by name.

Offsets are character positions, which is what GTK text buffers use, so results can be applied to a buffer directly.
"""
from __future__ import annotations

import os
import re
from bisect import bisect_left

from .safety import SKIP_DIRS, Project, is_secret_name
from .ignore import IgnoreMatcher

MAX_MATCHES = 5000
MAX_FILES = 5000


def find_all(text: str, query: str, case_sensitive: bool = False, whole_word: bool = False,
             limit: int = MAX_MATCHES) -> list[tuple[int, int]]:
    """Every (start, end) of query in text, in order and never overlapping. The query is plain text, not a pattern."""
    if not query:
        return []
    pattern = re.escape(query)
    if whole_word:
        pattern = rf'(?<!\w){pattern}(?!\w)'
    found: list[tuple[int, int]] = []
    for match in re.finditer(pattern, text, 0 if case_sensitive else re.IGNORECASE):
        found.append((match.start(), match.end()))
        if len(found) >= limit:
            break
    return found


def match_from(matches: list[tuple[int, int]], offset: int) -> int | None:
    """Index of the first match that starts at or after offset, wrapping to the first one. None when there are no matches."""
    if not matches:
        return None
    index = bisect_left([start for start, _end in matches], offset)
    return index if index < len(matches) else 0


def replace_all(text: str, matches: list[tuple[int, int]], replacement: str) -> str:
    """text with every match replaced. The matches must come from find_all on this same text."""
    pieces: list[str] = []
    position = 0
    for start, end in matches:
        pieces.append(text[position:start])
        pieces.append(replacement)
        position = end
    pieces.append(text[position:])
    return ''.join(pieces)


def parse_position(text: str, total_lines: int) -> tuple[int, int] | None:
    """'12' or '12:5' to (line, column), both from 1. A line past the end goes to the last line. None if it is not a number."""
    match = re.fullmatch(r'\s*(\d{1,7})\s*(?:[:,]\s*(\d{1,5}))?\s*', text or '')
    if not match or total_lines < 1:
        return None
    line = min(max(int(match.group(1)), 1), total_lines)
    column = max(int(match.group(2) or 1), 1)
    return line, column


def fuzzy_score(query: str, path: str) -> int | None:
    """How well query matches a file path (higher is better), or None when it does not match.

    A run of the query inside the file name beats the same letters spread over the path, and shorter paths win ties.
    """
    needle = query.strip().lower().replace(' ', '')
    if not needle:
        return 0
    lower = path.lower()
    name = lower.rsplit('/', 1)[-1]
    if name.startswith(needle):
        return 3000 - len(path)
    if needle in name:
        return 2000 - name.index(needle) * 4 - len(path)
    if needle in lower:
        return 1200 - lower.index(needle) - len(path)
    position, gaps = 0, 0
    for char in needle:
        found = lower.find(char, position)
        if found < 0:
            return None
        gaps += found - position
        position = found + 1
    return max(1, 800 - gaps * 3 - len(path))


def rank_files(paths: list[str], query: str, limit: int = 40) -> list[str]:
    """The best matches for query, best first. An empty query lists the first files alphabetically."""
    scored = [(score, path) for path in paths if (score := fuzzy_score(query, path)) is not None]
    scored.sort(key=lambda item: (-item[0], item[1].lower()))
    return [path for _score, path in scored[:limit]]


def project_files(project: Project, limit: int = MAX_FILES) -> list[str]:
    """Paths of the files the explorer would show, relative to the project, sorted. Secrets, symlinks and dependency folders are left out."""
    found: list[str] = []
    ignored = IgnoreMatcher(project)
    for folder, dirs, files in os.walk(project.root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not is_secret_name(d)
                         and not os.path.islink(os.path.join(folder, d))
                         and not ignored.ignored(os.path.relpath(os.path.join(folder, d), project.root).replace(os.sep, '/'), True))
        base = os.path.relpath(folder, project.root)
        for name in sorted(files):
            full = os.path.join(folder, name)
            rel = os.path.relpath(full, project.root).replace(os.sep, '/')
            if is_secret_name(name) or os.path.islink(full) or ignored.ignored(rel, False):
                continue
            found.append(rel)
            if len(found) >= limit:
                return sorted(found, key=str.lower)
    return sorted(found, key=str.lower)
