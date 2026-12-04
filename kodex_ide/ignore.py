"""Small, dependency-free reader for the useful parts of .gitignore semantics."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .safety import Project


@dataclass(frozen=True)
class _Rule:
    base: str
    pattern: str
    negate: bool
    directory_only: bool
    anchored: bool


def _glob_match(path: str, pattern: str) -> bool:
    """Match a gitignore glob where * and ? never cross a path separator."""
    pieces: list[str] = ['^']
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == '*':
            if index + 1 < len(pattern) and pattern[index + 1] == '*':
                index += 2
                if index < len(pattern) and pattern[index] == '/':
                    pieces.append('(?:.*/)?')
                    index += 1
                else:
                    pieces.append('.*')
                continue
            pieces.append('[^/]*')
        elif char == '?':
            pieces.append('[^/]')
        elif char == '[':
            end = pattern.find(']', index + 1)
            if end < 0:
                pieces.append(r'\[')
            else:
                group = pattern[index + 1:end]
                if group.startswith('!'):
                    group = '^' + group[1:]
                pieces.append('[' + group.replace('\\', r'\\') + ']')
                index = end
        else:
            pieces.append(re.escape(char))
        index += 1
    pieces.append('$')
    return re.match(''.join(pieces), path) is not None


class IgnoreMatcher:
    """Apply root and nested .gitignore rules in order, including negation."""

    def __init__(self, project: Project):
        self.project = project
        self.rules: list[_Rule] = []
        self._loaded: set[str] = set()
        self._lock = threading.RLock()
        self._load_for('')

    def _load_for(self, rel: str) -> None:
        parts = rel.replace('\\', '/').strip('/').split('/') if rel else []
        bases = ['']
        bases.extend('/'.join(parts[:index]) for index in range(1, len(parts) + 1))
        with self._lock:
            for base in bases:
                if base in self._loaded:
                    continue
                self._loaded.add(base)
                folder = self.project.root / base if base else self.project.root
                path = folder / '.gitignore'
                if path.is_symlink():
                    continue
                try:
                    lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
                except OSError:
                    continue
                for raw in lines:
                    line = raw.rstrip()
                    if not line or line.startswith('#'):
                        continue
                    negate = line.startswith('!')
                    if negate:
                        line = line[1:]
                    anchored = line.startswith('/') or '/' in line
                    line = line.replace(r'\ ', ' ')
                    directory_only = line.endswith('/')
                    line = line.strip('/')
                    if line:
                        self.rules.append(_Rule(base, line, negate, directory_only, anchored))

    def ignored(self, rel: str, is_dir: bool = False) -> bool:
        path = rel.replace('\\', '/').strip('/')
        parent = path.rsplit('/', 1)[0] if '/' in path else ''
        self._load_for(parent)
        parts = path.split('/') if path else []
        with self._lock:
            rules = tuple(self.rules)

        # Git does not allow an exception to re-include a child of an ignored
        # directory unless each ignored parent is itself re-included.
        for index in range(1, len(parts)):
            parent = '/'.join(parts[:index])
            if self._rule_result(parent, True, rules):
                return True
        return self._rule_result(path, is_dir, rules)

    @staticmethod
    def _rule_result(path: str, is_dir: bool, rules: tuple[_Rule, ...]) -> bool:
        ignored = False
        parts = path.split('/') if path else []
        for rule in rules:
            base_parts = rule.base.split('/') if rule.base else []
            if parts[:len(base_parts)] != base_parts:
                continue
            local = '/'.join(parts[len(base_parts):])
            if not local:
                continue
            candidates = local.split('/')
            matched = False
            if rule.anchored:
                matched = _glob_match(local, rule.pattern)
            else:
                matched = any(_glob_match(part, rule.pattern) for part in candidates)
            if rule.directory_only:
                # A file below an ignored directory is ignored as well.
                directory_match = any(_glob_match('/'.join(candidates[:i]), rule.pattern)
                                      for i in range(1, len(candidates) + (1 if is_dir else 0)))
                matched = directory_match
            if matched:
                ignored = not rule.negate
        return ignored

