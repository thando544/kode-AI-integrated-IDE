"""Tools with side effects. The agent asks the person before any of these run."""
from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import tomllib

from .common import ToolError, read_text
from .safety import Project

MAX_FILE_WRITE_BYTES = 256 * 1024
CHECK_TIMEOUT_S = 120
CHECK_EXCERPT_CHARS = 2_000


def atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(f'.{path.name}.kodex-tmp')
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    try:
        temporary.write_text(text, encoding='utf-8')
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def edit_file(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    path = project.resolve(str(args.get('path', '')))
    before = read_text(path)
    old, new = str(args.get('old_text', '')), str(args.get('new_text', ''))
    if not old:
        raise ToolError('old_text must not be empty. Use create_file for a new file.')
    found = before.count(old)
    if found != 1:
        raise ToolError(f'old_text matched {found} times. It must match exactly once. Read the file again and copy the lines exactly.')
    after = before.replace(old, new, 1)
    if len(after.encode()) > MAX_FILE_WRITE_BYTES:
        raise ToolError('The result would be larger than 256 KiB.')
    atomic_write(path, after)
    return {'edited': project.rel(path), 'lines_before': len(before.splitlines()), 'lines_after': len(after.splitlines())}


def create_file(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    rel = str(args.get('path', ''))
    if not rel.strip():
        raise ToolError('Give a file path.')
    path = project.resolve(rel, allow_missing=True)
    if path.exists():
        raise ToolError('That file already exists. Use edit_file.')
    content = str(args.get('content', ''))
    if len(content.encode()) > MAX_FILE_WRITE_BYTES:
        raise ToolError('The file would be larger than 256 KiB.')
    path.parent.mkdir(parents=True, exist_ok=True)
    # Resolve again after creating parents so a swapped symlink cannot redirect the write.
    path = project.resolve(project.rel(path), allow_missing=True)
    atomic_write(path, content)
    return {'created': project.rel(path), 'lines': len(content.splitlines())}


def check_command(project: Project, check: str) -> list[str] | None:
    root = project.root
    package = root / 'package.json'
    if package.is_file():
        scripts = _package_scripts(package)
        if check == 'test' and scripts.get('test'):
            return ['npm', 'run', '--silent', 'test']
        if check == 'typecheck':
            for name in ('typecheck', 'check'):
                if scripts.get(name):
                    return ['npm', 'run', '--silent', name]
    if check == 'typecheck':
        tsconfig = root / 'tsconfig.json'
        if tsconfig.is_file():
            local_tsc = root / 'node_modules' / '.bin' / 'tsc'
            tsc = str(local_tsc) if local_tsc.is_file() else shutil.which('tsc')
            if tsc:
                return [tsc, '--noEmit']
        python_checker = _python_checker(root)
        if python_checker:
            return python_checker
        if (root / 'go.mod').is_file() and shutil.which('go'):
            return ['go', 'vet', './...']
        if (root / 'Cargo.toml').is_file() and shutil.which('cargo'):
            return ['cargo', 'check', '--offline']
    if check == 'test' and ((root / 'pytest.ini').is_file() or (root / 'tests').is_dir() or (root / 'pyproject.toml').is_file()):
        return ['pytest', '-q', '-x'] if shutil.which('pytest') else ['python3', '-m', 'unittest', 'discover', '-q']
    return None


def _package_scripts(path: Path) -> dict[str, Any]:
    try:
        decoded: Any = json.loads(path.read_text('utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(decoded, dict):
        return {}
    manifest = cast(dict[str, Any], decoded)
    scripts: Any = manifest.get('scripts', {})
    return cast(dict[str, Any], scripts) if isinstance(scripts, dict) else {}


def _python_checker(root: Path) -> list[str] | None:
    config: dict[str, Any] = {}
    pyproject = root / 'pyproject.toml'
    if pyproject.is_file():
        try:
            config = tomllib.loads(pyproject.read_text('utf-8'))
        except (OSError, tomllib.TOMLDecodeError):
            config = {}
    tool_config: object = config.get('tool', {})
    if not isinstance(tool_config, dict):
        tool_config = {}
    configured = {
        'pyright': 'pyright' in tool_config or (root / 'pyrightconfig.json').is_file(),
        'mypy': (
            'mypy' in tool_config or (root / 'mypy.ini').is_file()
            or (root / '.mypy.ini').is_file()
            or _has_ini_section(root / 'setup.cfg', 'mypy')
        ),
        'ruff': (
            'ruff' in tool_config or (root / 'ruff.toml').is_file()
            or (root / '.ruff.toml').is_file()
        ),
    }
    for name in ('pyright', 'mypy', 'ruff'):
        if configured[name] and shutil.which(name):
            return [name, 'check', '.'] if name == 'ruff' else [name, '.']
    return None


def _has_ini_section(path: Path, section: str) -> bool:
    try:
        return any(line.strip().casefold() == f'[{section}]' for line in path.read_text('utf-8').splitlines())
    except OSError:
        return False


def run_checks(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    check = str(args.get('check', ''))
    if check not in ('typecheck', 'test'):
        raise ToolError('Choose typecheck or test.')
    command = check_command(project, check)
    if command is None:
        return {'check': check, 'status': 'not_configured', 'excerpt': ''}
    # Minimal environment: the IDE's own variables (tokens, keys) are not passed to project code.
    env = {'PATH': os.environ.get('PATH', ''), 'HOME': os.environ.get('HOME', ''), 'LANG': 'C.UTF-8', 'CI': '1'}
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, cwd=project.root, env=env)
    except subprocess.TimeoutExpired:
        return {'check': check, 'command': ' '.join(command), 'status': 'timed_out', 'excerpt': ''}
    except OSError as error:
        raise ToolError(f'Could not run the check: {error.strerror}') from error
    output = (done.stdout + done.stderr).replace(str(project.root), '<project>')
    return {'check': check, 'command': ' '.join(command), 'status': 'passed' if done.returncode == 0 else 'failed',
            'excerpt': '' if done.returncode == 0 else output[-CHECK_EXCERPT_CHARS:]}


def preview(project: Project, name: str, args: dict[str, Any]) -> str:
    """Describe a side-effecting call before the person approves it."""
    try:
        if name == 'edit_file':
            path = project.resolve(str(args.get('path', '')))
            before = read_text(path)
            old, new = str(args.get('old_text', '')), str(args.get('new_text', ''))
            count = before.count(old) if old else 0
            if count != 1:
                return f'edit_file {args.get("path")}: old_text matches {count} times (needs exactly 1). This edit will be refused.'
            after = before.replace(old, new, 1)
            rel = project.rel(path)
            return '\n'.join(difflib.unified_diff(before.splitlines(), after.splitlines(), f'a/{rel}', f'b/{rel}', lineterm='', n=3))
        if name == 'create_file':
            content = str(args.get('content', ''))
            head = '\n'.join(content.splitlines()[:30])
            return f'Create {args.get("path")} ({len(content.splitlines())} lines)\n\n{head}'
        if name == 'run_checks':
            command = check_command(project, str(args.get('check', '')))
            return f'Run the configured project {args.get("check")} checker: {" ".join(command) if command else "(none configured)"}'
    except Exception as error:  # noqa: BLE001 - a preview must never crash the approval prompt
        return f'{name}: {error}'
    return f'{name} {json.dumps(args)}'
