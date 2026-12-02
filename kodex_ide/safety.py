"""Path safety for one opened project folder.

Every path the model or the UI supplies is resolved here. A path that leaves the project,
passes through a symlink that escapes it, or names a secret is refused.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath


SKIP_DIRS = frozenset({
    '.git', 'node_modules', 'dist', 'build', '.next', 'coverage', '__pycache__', '.venv', 'venv',
    '.turbo', 'target', '.idea', '.gradle', '.mypy_cache', '.pytest_cache', 'vendor', '.secrets',
})
# Never readable, even when asked for by exact path.
BLOCKED_PARTS = frozenset({'.git', '.secrets'})
SECRET_NAMES = frozenset({'id_rsa', 'id_ed25519', 'id_ecdsa', '.netrc', '.npmrc', '.pypirc', 'secrets'})
SECRET_SUFFIXES = ('.pem', '.key', '.p12', '.pfx', '.sqlite', '.sqlite-wal', '.sqlite-shm', '.db')
TEMPLATE_SUFFIXES = ('.example', '.sample', '.template')


class PathError(Exception):
    """A path was refused. The message is safe to show to the model and the user."""


def is_secret_name(name: str) -> bool:
    lower = name.lower()
    if lower.endswith(TEMPLATE_SUFFIXES):
        return False
    return (
        lower == '.env' or lower.startswith('.env.') or lower in SECRET_NAMES
        or lower.endswith(SECRET_SUFFIXES) or lower.startswith('.secrets')
    )


class Project:
    """One opened folder. All file access goes through resolve()."""

    def __init__(self, root: str | os.PathLike[str]):
        path = Path(root).expanduser()
        if not path.is_dir():
            raise PathError('That is not a folder.')
        self.root = Path(os.path.realpath(path))
        if self.root == Path(self.root.anchor):
            raise PathError('Refusing to open the filesystem root.')
        self.name = self.root.name or str(self.root)

    def resolve(self, rel: str = '', *, allow_missing: bool = False) -> Path:
        if not isinstance(rel, str) or '\0' in rel:
            raise PathError('Invalid path.')
        rel = rel.strip()
        if rel in ('', '.', './'):
            return self.root
        pure = PurePosixPath(rel)
        if pure.is_absolute() or '..' in pure.parts:
            raise PathError('A path must be inside the project, written relative to its root.')
        self._check_parts(pure.parts)
        real = Path(os.path.realpath(self.root.joinpath(*pure.parts)))
        if real != self.root and self.root not in real.parents:
            raise PathError('That path leaves the project.')
        self._check_parts(real.relative_to(self.root).parts)
        if not allow_missing and not real.exists():
            raise PathError(f'Not found: {rel}')
        return real

    def rel(self, path: Path) -> str:
        relative = path.relative_to(self.root).as_posix()
        return '' if relative == '.' else relative

    @staticmethod
    def _check_parts(parts: tuple[str, ...]) -> None:
        for part in parts:
            if part in BLOCKED_PARTS:
                raise PathError('That folder is not available.')
            if is_secret_name(part):
                raise PathError('That file looks like a secret and is not available.')
