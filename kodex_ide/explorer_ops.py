"""Small, path-safe filesystem operations used only by the project explorer."""
from __future__ import annotations

import shutil
from pathlib import Path
from pathlib import PurePosixPath

from .safety import PathError, Project


def _resolve(project: Project, rel: str, *, allow_missing: bool = False) -> Path:
    path = project.resolve(rel, allow_missing=allow_missing)
    candidate = project.root
    for part in PurePosixPath(rel).parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise PathError('Symbolic links cannot be changed from the explorer.')
    return path


def _parent(project: Project, rel: str) -> Path:
    path = _resolve(project, rel)
    if not path.is_dir():
        raise PathError('The destination folder is unavailable.')
    return path


def create_file(project: Project, rel: str) -> str:
    path = _resolve(project, rel, allow_missing=True)
    _parent(project, project.rel(path.parent))
    try:
        with path.open('x', encoding='utf-8'):
            pass
    except FileExistsError as error:
        raise PathError('An item with that name already exists.') from error
    return project.rel(path)


def create_folder(project: Project, rel: str) -> str:
    path = _resolve(project, rel, allow_missing=True)
    _parent(project, project.rel(path.parent))
    try:
        path.mkdir()
    except FileExistsError as error:
        raise PathError('An item with that name already exists.') from error
    return project.rel(path)


def rename_item(project: Project, rel: str, new_name: str) -> str:
    if not new_name or '/' in new_name or '\\' in new_name:
        raise PathError('Enter a simple file or folder name.')
    source = _resolve(project, rel)
    destination_rel = f'{project.rel(source.parent)}/{new_name}'.lstrip('/')
    destination = _resolve(project, destination_rel, allow_missing=True)
    if destination.exists():
        raise PathError('An item with that name already exists.')
    try:
        source.rename(destination)
    except OSError as error:
        raise PathError(f'Could not rename this item: {error.strerror or error}.') from error
    return project.rel(destination)


def delete_item(project: Project, rel: str) -> None:
    path = _resolve(project, rel)
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as error:
        raise PathError(f'Could not delete this item: {error.strerror or error}.') from error
