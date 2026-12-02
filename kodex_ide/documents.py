"""Open documents: text, unsaved-change tracking, safe saving and "changed on disk" detection. No GUI code here.

A save must never silently overwrite what the assistant wrote, and the assistant must never silently
overwrite something you typed but have not saved.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .common import MAX_READ_BYTES
from .safety import PathError, Project

MAX_EDIT_BYTES = MAX_READ_BYTES  # the same 1 MiB ceiling the assistant tools use


class DocumentError(Exception):
    """Something the person should be told, in plain words."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Document:
    rel: str
    path: Path
    saved_text: str
    saved_digest: str
    text: str
    newline: str = '\n'
    final_newline: bool = True
    editable: bool = True
    reason: str = ''
    external_change: bool = False

    @property
    def dirty(self) -> bool:
        return self.text != self.saved_text


class Documents:
    def __init__(self, project: Project):
        self.project = project
        self.open: dict[str, Document] = {}

    def load(self, rel: str) -> Document:
        """Open a file, or return the one already open (keeping any unsaved typing)."""
        existing = self.open.get(rel)
        if existing is not None:
            return existing
        try:
            path = self.project.resolve(rel)
        except PathError as error:
            raise DocumentError(str(error)) from error
        document = self._read(rel, path)
        self.open[rel] = document
        return document

    def _read(self, rel: str, path: Path) -> Document:
        if not path.is_file():
            raise DocumentError('That is not a file.')
        data = path.read_bytes()
        editable, reason = True, ''
        if len(data) > MAX_EDIT_BYTES:
            editable, reason, data = False, 'Larger than 1 MiB, so it opens read-only (and is cut short).', data[:MAX_EDIT_BYTES]
        elif b'\0' in data:
            raise DocumentError('That file is not text.')
        text = data.decode('utf-8', errors='replace')
        if '\ufffd' in text and editable:
            editable, reason = False, 'Not valid UTF-8, so it opens read-only to avoid damaging it.'
        newline = '\r\n' if '\r\n' in text else '\n'
        body = text.replace('\r\n', '\n')
        return Document(rel, path, body, digest(data), body, newline, text.endswith('\n') or text == '', editable, reason)

    def set_text(self, rel: str, text: str) -> None:
        document = self.open[rel]
        if document.editable:
            document.text = text

    def check_disk(self, rel: str) -> str:
        """'same', 'changed' (someone else wrote it) or 'missing'."""
        document = self.open[rel]
        try:
            current = digest(document.path.read_bytes())
        except OSError:
            return 'missing'
        return 'same' if current == document.saved_digest else 'changed'

    def save(self, rel: str, overwrite: bool = False) -> None:
        document = self.open[rel]
        if not document.editable:
            raise DocumentError(document.reason or 'This file is read-only.')
        if not overwrite and self.check_disk(rel) == 'changed':
            document.external_change = True
            raise DocumentError('This file changed on disk since you opened it. Reload it, or save anyway to overwrite those changes.')
        text = document.text
        if text and document.final_newline and not text.endswith('\n'):
            text += '\n'
        data = text.replace('\n', document.newline).encode('utf-8')
        if len(data) > MAX_EDIT_BYTES:
            raise DocumentError('The file would be larger than 1 MiB.')
        try:
            self.project.resolve(rel)  # still inside the project at the moment of writing
            temporary = document.path.with_name(f'.{document.path.name}.kodex-tmp')
            mode = document.path.stat().st_mode & 0o777 if document.path.exists() else 0o644
            try:
                with open(temporary, 'wb') as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, mode)
                os.replace(temporary, document.path)
            finally:
                if temporary.exists():
                    temporary.unlink()
        except PathError as error:
            raise DocumentError(str(error)) from error
        except OSError as error:
            raise DocumentError(f'Could not save: {error.strerror}') from error
        document.saved_text = document.text = text
        document.saved_digest = digest(data)
        document.external_change = False

    def reload(self, rel: str) -> Document:
        """Throw away unsaved typing and read the file again."""
        fresh = self._read(rel, self.open[rel].path)
        self.open[rel] = fresh
        return fresh

    def close(self, rel: str) -> None:
        self.open.pop(rel, None)

    def dirty_files(self) -> list[str]:
        return sorted(rel for rel, document in self.open.items() if document.dirty)

    @staticmethod
    def normalize(rel: str) -> str:
        """'./src//app.py' and 'src/app.py' are the same file, so they must find the same open document."""
        return PurePosixPath(rel.strip()).as_posix() if rel.strip() else ''

    def assistant_may_edit(self, rel: str) -> str | None:
        """None when the assistant may change this file, otherwise the reason it must not."""
        document = self.open.get(self.normalize(rel))
        if document is not None and document.dirty:
            return 'You have unsaved changes in this file. Save or discard them before the assistant edits it.'
        return None

    def refresh_after_assistant_edit(self, rel: str) -> Document | None:
        """The assistant wrote this file. Re-read it so the editor shows the new text."""
        rel = self.normalize(rel)
        return self.reload(rel) if rel in self.open else None
