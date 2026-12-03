"""Content fingerprints and bounded file-text cache for intelligence analysis.

Never bypasses Project.resolve. Secret paths are refused by safety before they
reach this module.

Fingerprints are metadata identities (path, size, mtime, and when available
ctime/inode/device), not cryptographic content hashes. They can miss content
edits on filesystems where those fields are unavailable, unstable, or do not
follow POSIX status-change semantics (notably Windows ``st_ctime``).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..common import MAX_READ_BYTES, ToolError, read_text
from ..safety import Project

# Intelligence may inspect slightly larger config/source files than the agent tool,
# but still refuse multi-megabyte blobs.
INTEL_MAX_BYTES = MAX_READ_BYTES
MAX_CACHED_FILES = 400


def fingerprint(path: Path, stat_result: Any) -> str:
    """Deterministic metadata fingerprint from an existing ``stat`` result.

    Uses absolute path, size, ``mtime_ns``, and optional ``ctime_ns`` / ``st_ino`` /
    ``st_dev`` when present. Missing optional fields fall back to ``0`` so callers
    never crash. Does not re-stat the filesystem.
    """
    size = _stat_int(stat_result, 'st_size')
    mtime_ns = _stat_int(stat_result, 'st_mtime_ns')
    ctime_ns = _stat_int(stat_result, 'st_ctime_ns')
    ino = _stat_int(stat_result, 'st_ino')
    dev = _stat_int(stat_result, 'st_dev')
    raw = f'{path.as_posix()}|{size}|{mtime_ns}|{ctime_ns}|{ino}|{dev}'.encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def _stat_int(stat_result: Any, name: str) -> int:
    try:
        value = getattr(stat_result, name, 0)
    except Exception:
        return 0
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


@dataclass
class CachedText:
    path: str
    fingerprint: str
    text: str
    lines: list[str]


class ContentCache:
    """Deduplicate reads within one analysis pass. Invalidates when metadata fingerprint changes."""

    def __init__(self, project: Project, max_files: int = MAX_CACHED_FILES):
        self.project = project
        self.max_files = max_files
        self._by_path: dict[str, CachedText] = {}
        self.hits = 0
        self.misses = 0
        self.refusals = 0

    def clear(self) -> None:
        self._by_path.clear()
        self.hits = self.misses = self.refusals = 0

    def get_text(self, rel: str) -> CachedText | None:
        """Return text for a project-relative path, or None when unreadable/binary/too large."""
        try:
            path = self.project.resolve(rel)
        except Exception:
            self.refusals += 1
            return None
        if not path.is_file() or path.is_symlink():
            self.refusals += 1
            return None
        try:
            stat = path.stat()
        except OSError:
            self.refusals += 1
            return None
        if stat.st_size > INTEL_MAX_BYTES:
            self.refusals += 1
            return None
        key = self.project.rel(path)
        fp = fingerprint(path, stat)
        cached = self._by_path.get(key)
        if cached and cached.fingerprint == fp:
            self.hits += 1
            return cached
        try:
            text = read_text(path)
        except ToolError:
            self.refusals += 1
            return None
        entry = CachedText(path=key, fingerprint=fp, text=text, lines=text.splitlines())
        if len(self._by_path) >= self.max_files and key not in self._by_path:
            # Drop an arbitrary old entry; analysis is bounded and deterministic enough.
            self._by_path.pop(next(iter(self._by_path)))
        self._by_path[key] = entry
        self.misses += 1
        return entry

    def line_excerpt(self, rel: str, start: int, end: int | None = None, limit: int = 160) -> str:
        cached = self.get_text(rel)
        if cached is None or not cached.lines:
            return ''
        start = max(1, start)
        end = min(end or start, len(cached.lines))
        chunk = cached.lines[start - 1:end]
        text = '\n'.join(chunk).strip()
        return text if len(text) <= limit else text[:limit] + '…'

    def stats(self) -> dict[str, int]:
        return {'hits': self.hits, 'misses': self.misses, 'refusals': self.refusals, 'cached_files': len(self._by_path)}
