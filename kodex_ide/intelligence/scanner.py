"""Walk a project and produce FileRecords without reading file bodies."""
from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..safety import SKIP_DIRS, Project, is_secret_name
from ..ignore import IgnoreMatcher
from .cache import fingerprint
from .classify import classify_file, evidence_scope
from .types import FileRecord

DEFAULT_SCAN_LIMIT = 20_000
DEFAULT_MAX_FILE_BYTES = 1_048_576


@dataclass
class ScanResult:
    root: str
    files: list[FileRecord] = field(default_factory=list)
    directories: list[str] = field(default_factory=list)
    languages: dict[str, int] = field(default_factory=dict)
    kind_counts: dict[str, int] = field(default_factory=dict)
    truncated: bool = False
    files_seen: int = 0
    skipped_dirs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            'root': self.root,
            'files_indexed': len(self.files),
            'files_seen': self.files_seen,
            'directories': len(self.directories),
            'truncated': self.truncated,
            'languages_by_file_count': self.languages,
            'kind_counts': self.kind_counts,
            'skipped_dirs_sample': self.skipped_dirs[:40],
            'files': [item.to_dict() for item in self.files],
        }


def scan_repository(
    project: Project,
    *,
    scan_limit: int = DEFAULT_SCAN_LIMIT,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> ScanResult:
    """Discover files under the project root. Read-only: metadata only, no writes."""
    result = ScanResult(root=project.name)
    lang_counts: Counter[str] = Counter()
    kind_counts: Counter[str] = Counter()
    skipped: list[str] = []
    ignored = IgnoreMatcher(project)

    for current, dirs, files in os.walk(project.root, followlinks=False):
        current_path = Path(current)
        # Prune ignored / secret directories in-place so os.walk does not descend.
        keep: list[str] = []
        for name in sorted(dirs, key=str.lower):
            child = current_path / name
            rel_dir = project.rel(child)
            if name in SKIP_DIRS or is_secret_name(name) or child.is_symlink() or ignored.ignored(rel_dir, True):
                skipped.append(rel_dir + '/')
                continue
            keep.append(name)
            result.directories.append(rel_dir)
        dirs[:] = keep

        for name in sorted(files, key=str.lower):
            result.files_seen += 1
            if result.files_seen > scan_limit:
                result.truncated = True
                result.languages = dict(lang_counts.most_common())
                result.kind_counts = dict(kind_counts.most_common())
                result.skipped_dirs = skipped
                return result
            if is_secret_name(name):
                rel = project.rel(current_path / name)
                record = FileRecord(
                    path=rel, kind='secret', language=None, bytes=0, mtime_ns=0,
                    fingerprint='secret', scope='unknown', skipped_reason='secret_name',
                )
                result.files.append(record)
                kind_counts['secret'] += 1
                continue
            path = current_path / name
            if path.is_symlink():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            rel = project.rel(path)
            if ignored.ignored(rel, False):
                continue
            binary_hint = False
            skipped_reason = None
            if stat.st_size > max_file_bytes:
                skipped_reason = 'too_large'
                binary_hint = True
            kind, language = classify_file(rel, is_secret=False, is_binary_hint=binary_hint)
            # Probe a tiny prefix for NUL only when still classified as source-like and small enough.
            if skipped_reason is None and kind in {'source', 'test', 'config', 'manifest', 'documentation', 'migration'} and stat.st_size:
                try:
                    with path.open('rb') as handle:
                        sample = handle.read(2048)
                    if b'\0' in sample:
                        kind, language = 'binary', None
                        skipped_reason = 'binary'
                except OSError:
                    skipped_reason = 'unreadable'
            fp = fingerprint(path, stat)
            record = FileRecord(
                path=rel, kind=kind, language=language, bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns, fingerprint=fp, scope=evidence_scope(rel, kind),
                skipped_reason=skipped_reason,
            )
            result.files.append(record)
            kind_counts[kind] += 1
            if language and kind not in {'secret', 'binary', 'asset'}:
                lang_counts[language] += 1

    result.languages = dict(lang_counts.most_common())
    result.kind_counts = dict(kind_counts.most_common())
    result.skipped_dirs = skipped
    return result


def files_of_kind(scan: ScanResult, *kinds: str) -> list[FileRecord]:
    wanted = set(kinds)
    return [item for item in scan.files if item.kind in wanted]
