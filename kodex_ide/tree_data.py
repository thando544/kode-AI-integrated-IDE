"""What the explorer shows for a folder. Pure data so the ordering and hiding rules can be tested."""
from __future__ import annotations

from .safety import SKIP_DIRS, Project, is_secret_name
from .ignore import IgnoreMatcher


def list_children(project: Project, rel: str, ignored: IgnoreMatcher | None = None) -> list[tuple[str, str, bool]]:
    """(name, path relative to the project, is_folder) for one folder.

    Folders come first, then files, each sorted case-insensitively. Symlinks, secrets and dependency folders are left out.
    """
    base = project.root / rel if rel else project.root
    ignored = ignored or IgnoreMatcher(project)
    try:
        items = sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError:
        return []
    out: list[tuple[str, str, bool]] = []
    for item in items:
        if item.is_symlink() or is_secret_name(item.name):
            continue
        child = f'{rel}/{item.name}' if rel else item.name
        if ignored.ignored(child, item.is_dir()):
            continue
        if item.is_dir():
            if item.name not in SKIP_DIRS:
                out.append((item.name, child, True))
        elif item.is_file():
            out.append((item.name, child, False))
    return out
