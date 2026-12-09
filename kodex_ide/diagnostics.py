"""Safe, non-executing diagnostics for files open in the editor."""
from __future__ import annotations

import ast
import json
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from importlib.machinery import PathFinder
from pathlib import Path
from typing import Any

from .safety import Project


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    column: int
    severity: str
    message: str
    source: str = 'KODEX'
    code: str = ''

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def supports_diagnostics(path: str) -> bool:
    return Path(path).suffix.casefold() in {'.py', '.json', '.toml', '.xml'}


def diagnose_text(project: Project, path: str, text: str) -> list[Diagnostic]:
    """Parse supported text formats and resolve Python imports without importing user code."""
    suffix = Path(path).suffix.casefold()
    if suffix == '.py':
        return _diagnose_python(project, path, text)
    if suffix == '.json':
        try:
            json.loads(text)
        except json.JSONDecodeError as error:
            return [_syntax_error(path, error.lineno, error.colno, error.msg, 'json.syntax')]
    elif suffix == '.toml':
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            return [_syntax_error(path, error.lineno, error.colno, str(error), 'toml.syntax')]
    elif suffix == '.xml':
        try:
            ET.fromstring(text)
        except ET.ParseError as error:
            line, column = error.position
            return [_syntax_error(path, line, column + 1, str(error), 'xml.syntax')]
    return []


def _diagnose_python(project: Project, path: str, text: str) -> list[Diagnostic]:
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError as error:
        return [_syntax_error(
            path, error.lineno or 1, error.offset or 1,
            error.msg, 'python.syntax',
        )]

    local_paths = [str(project.root), str(project.root / 'src')]
    environment_paths = _python_environment_paths(project)
    search_paths = list(dict.fromkeys([*local_paths, *environment_paths]))
    diagnostics: list[Diagnostic] = []
    seen: set[tuple[str, int, int]] = set()

    for node in ast.walk(tree):
        imports: list[tuple[str, int, int]] = []
        if isinstance(node, ast.Import):
            imports.extend((alias.name, node.lineno, node.col_offset) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.append((node.module, node.lineno, node.col_offset))
        for name, line, column in imports:
            module = name.split('.', 1)[0]
            key = (module, line, column)
            if key in seen or _module_available(module, search_paths):
                continue
            seen.add(key)
            diagnostics.append(Diagnostic(
                path=path,
                line=line,
                column=column + 1,
                severity='warning',
                message=(
                    f"Import '{module}' was not found in the project environment. "
                    'Optional imports and dynamic package layouts may need manual review.'
                ),
                code='python.unresolved-import',
            ))
    return diagnostics


def _python_environment_paths(project: Project) -> list[str]:
    for name in ('.venv', 'venv'):
        environment = project.root / name
        if environment.is_symlink() or not environment.is_dir():
            continue
        candidates = [
            *environment.glob('lib/python*/site-packages'),
            environment / 'Lib' / 'site-packages',
        ]
        return [str(path) for path in candidates if path.is_dir() and not path.is_symlink()]
    return [str(Path(path)) for path in sys.path if path and Path(path).is_dir()]


def _module_available(module: str, search_paths: list[str]) -> bool:
    if module in sys.builtin_module_names or module in sys.stdlib_module_names:
        return True
    try:
        return PathFinder.find_spec(module, search_paths) is not None
    except (ImportError, OSError, ValueError):
        return False


def _syntax_error(path: str, line: int, column: int, message: str, code: str) -> Diagnostic:
    return Diagnostic(
        path=path,
        line=max(1, line),
        column=max(1, column),
        severity='error',
        message=message,
        code=code,
    )
