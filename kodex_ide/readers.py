"""Read-only tools: list, read, search, project overview and architecture report."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .common import MAX_READ_LINES, ToolError, clip, int_arg, read_text
from .diagnostics import diagnose_text, supports_diagnostics
from .intelligence import RepositoryIntelligence
from .safety import SKIP_DIRS, Project, is_secret_name
from .ignore import IgnoreMatcher

MAX_ENTRIES = 200
MAX_MATCHES = 40
# Kept for compatibility with older callers/tests that imported these names.
SCAN_LIMIT = 20_000
MANIFESTS = (
    'README.md', 'README', 'readme.md', 'package.json', 'pyproject.toml', 'requirements.txt', 'setup.py',
    'pom.xml', 'build.gradle', 'build.gradle.kts', 'Cargo.toml', 'go.mod', 'Makefile', 'CMakeLists.txt',
    'tsconfig.json', 'docker-compose.yml',
)


def list_dir(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    base = project.resolve(str(args.get('path', '') or ''))
    if not base.is_dir():
        raise ToolError('That is not a directory.')
    depth = int_arg(args.get('depth'), 1, 1, 3)
    entries: list[dict[str, Any]] = []
    truncated = False
    ignored = IgnoreMatcher(project)
    queue: list[tuple[Path, int]] = [(base, 0)]
    while queue and not truncated:
        directory, level = queue.pop(0)
        try:
            children = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            continue
        for child in children:
            if len(entries) >= MAX_ENTRIES:
                truncated = True
                break
            if is_secret_name(child.name):
                continue
            rel = project.rel(child)
            if child.is_symlink():
                entries.append({'path': rel, 'kind': 'symlink'})
            elif child.is_dir():
                skip = child.name in SKIP_DIRS
                if ignored.ignored(rel, True):
                    continue
                entries.append({'path': rel + '/', 'kind': 'dir', **({'contents': 'skipped'} if skip else {})})
                if not skip and level + 1 < depth:
                    queue.append((child, level + 1))
            elif child.is_file():
                if ignored.ignored(rel, False):
                    continue
                try:
                    size = child.stat().st_size
                except OSError:
                    entries.append({'path': rel, 'kind': 'file', 'unreadable': True})
                    continue
                entries.append({'path': rel, 'kind': 'file', 'bytes': size})
    return {'path': project.rel(base), 'entries': entries, 'truncated': truncated}


def read_file(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    path = project.resolve(str(args.get('path', '')))
    lines = read_text(path).splitlines()
    start = int_arg(args.get('start'), 1, 1, 1_000_000)
    end = int_arg(args.get('end'), start + MAX_READ_LINES - 1, start, 1_000_000)
    if lines and start > len(lines):
        raise ToolError(f'That line is past the end of the file ({len(lines)} lines).')
    last = min(end, start + MAX_READ_LINES - 1, len(lines))
    chunk = [{'line': n, 'text': clip(lines[n - 1])} for n in range(start, last + 1)]
    return {'path': project.rel(path), 'start': start if chunk else 0, 'end': last if chunk else 0,
            'total_lines': len(lines), 'more_below': last < len(lines), 'lines': chunk}


def diagnose_file(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    path = project.resolve(str(args.get('path', '')))
    text = read_text(path)
    rel = project.rel(path)
    diagnostics = diagnose_text(project, rel, text)
    return {
        'path': rel,
        'supported': supports_diagnostics(rel),
        'diagnostics': [item.to_dict() for item in diagnostics],
        'checked': 'built-in-safe-parsers' if supports_diagnostics(rel) else 'unsupported',
    }


def search_code(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get('query', '')).strip()
    if not query or len(query) > 200:
        raise ToolError('Give a search phrase of 1 to 200 characters.')
    base = project.resolve(str(args.get('path', '') or ''))
    if shutil.which('rg') is None:
        raise ToolError('ripgrep (rg) is not installed.')
    command = ['rg', '--json', '--fixed-strings', '--max-count', '8', '--max-filesize', '1M']
    for pattern in (*(f'!**/{name}/**' for name in SKIP_DIRS), '!**/.env', '!**/.env.*', '!**/*.sqlite*', '!**/*.pem', '!**/*.key', '!**/secrets/**'):
        command += ['--glob', pattern]
    command += ['--', query, str(base)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10, cwd=project.root)
    except subprocess.TimeoutExpired as error:
        raise ToolError('The search timed out. Narrow it with a path.') from error
    matches: list[dict[str, Any]] = []
    truncated = False
    for raw in done.stdout.splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if event.get('type') != 'match':
            continue
        if len(matches) >= MAX_MATCHES:
            truncated = True
            break
        data = event['data']
        try:
            rel = project.rel(Path(os.path.realpath(data['path']['text'])))
        except (ValueError, KeyError):
            continue
        matches.append({'path': rel, 'line': data['line_number'], 'text': clip(data['lines'].get('text', '').rstrip('\n'), 180)})
    return {'query': query, 'matches': matches, 'truncated': truncated}


def project_overview(project: Project, _args: dict[str, Any]) -> dict[str, Any]:
    """Structured repository overview from the read-only intelligence engine."""
    overview = RepositoryIntelligence(project).overview()
    # Preserve a compact manifest excerpt map for models that expect the old shape.
    manifests: dict[str, Any] = {}
    for name in MANIFESTS:
        candidate = project.root / name
        if candidate.is_file() and not candidate.is_symlink():
            try:
                lines = read_text(candidate).splitlines()
            except ToolError:
                continue
            manifests[name] = {
                'lines': len(lines),
                'text': '\n'.join(clip(line, 200) for line in lines[:80]),
                'truncated': len(lines) > 80,
            }
    overview['manifests'] = manifests
    overview['top_level'] = list_dir(project, {'path': '', 'depth': 1})['entries']
    return overview


def architecture_report(project: Project, args: dict[str, Any]) -> dict[str, Any]:
    """Full evidence-backed architecture report. Read-only; never executes project code."""
    force = bool(args.get('force')) if isinstance(args, dict) else False
    section = str(args.get('section') or 'all').strip().lower() if isinstance(args, dict) else 'all'
    report = RepositoryIntelligence(project).analyze(force=force)
    if section in ('', 'all'):
        return report
    mapping = {
        'overview': 'project_overview',
        'project_overview': 'project_overview',
        'stack': 'technology_stack',
        'technology_stack': 'technology_stack',
        'entrypoints': 'application_entry_points',
        'application_entry_points': 'application_entry_points',
        'modules': 'module_map',
        'module_map': 'module_map',
        'dependencies': 'dependency_map',
        'dependency_map': 'dependency_map',
        'data_flow': 'data_flow_analysis',
        'data_flow_analysis': 'data_flow_analysis',
        'testing': 'testing_infrastructure',
        'testing_infrastructure': 'testing_infrastructure',
        'conventions': 'conventions',
        'observations': 'architectural_observations',
        'architectural_observations': 'architectural_observations',
        'limitations': 'known_limitations',
        'known_limitations': 'known_limitations',
        'mermaid': 'architecture_diagram_mermaid',
        'architecture_diagram_mermaid': 'architecture_diagram_mermaid',
    }
    key = mapping.get(section)
    if key is None:
        raise ToolError(
            'Unknown section. Use all, overview, stack, entrypoints, modules, dependencies, '
            'data_flow, testing, conventions, observations, limitations, or mermaid.'
        )
    return {
        'section': key,
        'project': project.name,
        key: report.get(key),
        'known_limitations': report.get('known_limitations'),
    }
