"""Deterministic application entry-point candidates with evidence."""
from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from .cache import ContentCache
from .manifests import ManifestInfo
from .scanner import ScanResult, files_of_kind
from .types import Evidence, Finding

_MAIN_PY = re.compile(r'''if\s+__name__\s*==\s*['"]__main__['"]''')
_JAVA_MAIN = re.compile(r'public\s+static\s+void\s+main\s*\(')
_GO_MAIN = re.compile(r'^func\s+main\s*\(\s*\)', re.M)
_C_MAIN = re.compile(r'\bint\s+main\s*\(')
_SPRING_APP = re.compile(r'@SpringBootApplication')
_FASTAPI = re.compile(r'\b(FastAPI|Flask)\s*\(')
_DJANGO_MANAGE = re.compile(r'execute_from_command_line')
_EXPRESS = re.compile(r'\b(express|Router|createServer)\s*\(')
_LISTEN = re.compile(r'\.(listen|serve)\s*\(')


def discover_entrypoints(
    scan: ScanResult,
    cache: ContentCache,
    manifests: list[ManifestInfo],
) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_from_manifests(manifests, cache))
    findings.extend(_from_source_patterns(scan, cache))
    return _dedupe(findings)


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str]] = set()
    unique: list[Finding] = []
    for item in findings:
        key = (item.title, item.evidence[0].path if item.evidence else item.detail)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _finding(title: str, detail: str, status: str, path: str, start: int | None, excerpt: str) -> Finding:
    return Finding(
        title=title,
        detail=detail,
        status=status,  # type: ignore[arg-type]
        category='entrypoint',
        evidence=[Evidence(path=path, start_line=start, end_line=start, excerpt=excerpt, status=status)],  # type: ignore[arg-type]
    )


def _from_manifests(manifests: list[ManifestInfo], cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    for manifest in manifests:
        name = manifest.path.rsplit('/', 1)[-1]
        if name == 'package.json':
            out.extend(_node_entries(manifest, cache))
        elif name == 'pyproject.toml':
            out.extend(_pyproject_entries(manifest, cache))
        elif name == 'Cargo.toml':
            out.extend(_cargo_entries(manifest, cache))
        elif name == 'composer.json' and manifest.raw_summary.get('name'):
            cached = cache.get_text(manifest.path)
            if cached:
                data = json.loads(cached.text)
                autoload = (data.get('autoload') or {}).get('psr-4')
                if autoload:
                    out.append(_finding(
                        'PHP Composer package',
                        'Composer autoload present; web entry is often public/index.php.',
                        'inferred', manifest.path, None, 'autoload.psr-4',
                    ))
    return out


def _node_entries(manifest: ManifestInfo, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    summary = manifest.raw_summary
    for field in ('main', 'module'):
        value = summary.get(field)
        if isinstance(value, str) and value:
            out.append(_finding(
                f'Node {field} entry',
                f'package.json "{field}" points to {value}.',
                'verified', manifest.path, _line_in(cache, manifest.path, value), f'"{field}": "{value}"',
            ))
    bin_field = summary.get('bin')
    if isinstance(bin_field, str):
        out.append(_finding('Node bin entry', f'package.json bin → {bin_field}.', 'verified',
                            manifest.path, _line_in(cache, manifest.path, bin_field), bin_field))
    elif isinstance(bin_field, dict):
        for key, value in bin_field.items():
            out.append(_finding(f'Node bin:{key}', f'package.json bin.{key} → {value}.', 'verified',
                                manifest.path, _line_in(cache, manifest.path, str(value)), f'{key}: {value}'))
    for script_name in ('start', 'dev', 'serve'):
        command = manifest.scripts.get(script_name)
        if command:
            out.append(_finding(
                f'npm script:{script_name}',
                f'Runnable script "{script_name}": {command}',
                'verified', manifest.path, _line_in(cache, manifest.path, script_name), command,
            ))
    return out


def _pyproject_entries(manifest: ManifestInfo, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    for name, target in manifest.scripts.items():
        out.append(_finding(
            f'Python script:{name}',
            f'pyproject script {name} = {target}',
            'verified', manifest.path, _line_in(cache, manifest.path, name), f'{name} = {target}',
        ))
    cached = cache.get_text(manifest.path)
    if cached:
        try:
            data = tomllib.loads(cached.text)
        except tomllib.TOMLDecodeError:
            return out
        poetry_scripts = ((data.get('tool') or {}).get('poetry') or {}).get('scripts') or {}
        if isinstance(poetry_scripts, dict):
            for name, target in poetry_scripts.items():
                out.append(_finding(
                    f'Poetry script:{name}', f'{name} = {target}', 'verified',
                    manifest.path, _line_in(cache, manifest.path, str(name)), str(target),
                ))
    return out


def _cargo_entries(manifest: ManifestInfo, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    # Conventional binary.
    if any(item.path == 'src/main.rs' for item in []):
        pass
    cached = cache.get_text(manifest.path)
    if cached is None:
        return out
    try:
        data = tomllib.loads(cached.text)
    except tomllib.TOMLDecodeError:
        return out
    package = data.get('package') or {}
    if package.get('name'):
        # src/main.rs is the default binary when present; verified later by source scan.
        out.append(_finding(
            'Rust package',
            f'Cargo package "{package.get("name")}" — default binary is typically src/main.rs when present.',
            'inferred', manifest.path, _line_in(cache, manifest.path, 'name'), str(package.get('name')),
        ))
    for block in data.get('bin') or []:
        if isinstance(block, dict) and block.get('path'):
            out.append(_finding(
                f'Rust bin:{block.get("name", block["path"])}',
                f'Cargo [[bin]] path = {block["path"]}',
                'verified', manifest.path, _line_in(cache, manifest.path, block['path']), block['path'],
            ))
    return out


def _from_source_patterns(scan: ScanResult, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    # Prefer likely entry files first to bound work.
    preferred_names = {
        'main.py', 'app.py', 'server.py', 'wsgi.py', 'asgi.py', 'manage.py', '__main__.py',
        'main.ts', 'main.js', 'index.ts', 'index.js', 'server.ts', 'server.js', 'app.ts', 'app.js',
        'main.go', 'main.rs', 'Program.cs', 'Application.java', 'Main.java', 'index.php',
    }
    source_files = [item for item in files_of_kind(scan, 'source') if item.skipped_reason is None]
    ordered = sorted(
        source_files,
        key=lambda item: (0 if item.path.rsplit('/', 1)[-1] in preferred_names else 1, item.path),
    )
    inspected = 0
    for record in ordered:
        if inspected >= 120:
            break
        name = record.path.rsplit('/', 1)[-1]
        # Always inspect preferred names and shallow paths.
        depth = record.path.count('/')
        if name not in preferred_names and depth > 3 and inspected > 40:
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        inspected += 1
        text = cached.text
        path = record.path
        if name == 'manage.py' and _DJANGO_MANAGE.search(text):
            line = _match_line(cached.lines, _DJANGO_MANAGE)
            out.append(_finding('Django manage.py', 'Django management entry point.', 'verified', path, line,
                                cached.lines[line - 1].strip() if line else 'execute_from_command_line'))
        if _MAIN_PY.search(text):
            line = _match_line(cached.lines, _MAIN_PY)
            out.append(_finding('Python __main__', 'Python module executable via __main__.', 'verified', path, line,
                                cached.lines[line - 1].strip() if line else 'if __name__'))
        if _FASTAPI.search(text):
            line = _match_line(cached.lines, _FASTAPI)
            out.append(_finding('Python web app object', 'Flask/FastAPI application object constructed.', 'verified',
                                path, line, cached.lines[line - 1].strip() if line else 'FastAPI/Flask'))
        if name == 'main.rs' or path.endswith('/src/main.rs'):
            out.append(_finding('Rust main.rs', 'Rust binary crate entry file.', 'verified', path, 1,
                                cache.line_excerpt(path, 1, 3)))
        if record.language == 'Go' and 'package main' in text and _GO_MAIN.search(text):
            line = _match_line(cached.lines, _GO_MAIN)
            out.append(_finding('Go main', 'Go package main with func main.', 'verified', path, line,
                                cached.lines[line - 1].strip() if line else 'func main()'))
        if record.language in {'C', 'C++', 'C/C++ header'} and _C_MAIN.search(text):
            line = _match_line(cached.lines, _C_MAIN)
            out.append(_finding('C/C++ main', 'C/C++ int main present.', 'verified', path, line,
                                cached.lines[line - 1].strip() if line else 'int main'))
        if _JAVA_MAIN.search(text):
            line = _match_line(cached.lines, _JAVA_MAIN)
            out.append(_finding('Java main', 'Java public static void main.', 'verified', path, line,
                                cached.lines[line - 1].strip() if line else 'public static void main'))
        if _SPRING_APP.search(text):
            line = _match_line(cached.lines, _SPRING_APP)
            out.append(_finding('Spring Boot application', '@SpringBootApplication entry class.', 'verified',
                                path, line, '@SpringBootApplication'))
        if record.language in {'JavaScript', 'TypeScript'} and (_EXPRESS.search(text) or _LISTEN.search(text)):
            if name in preferred_names or _LISTEN.search(text):
                line = _match_line(cached.lines, _LISTEN) or _match_line(cached.lines, _EXPRESS)
                out.append(_finding('Node HTTP server', 'HTTP listen/server bootstrap pattern found.', 'inferred',
                                    path, line, cached.lines[line - 1].strip() if line else 'listen'))
        if name == 'index.php' or path.endswith('/public/index.php'):
            out.append(_finding('PHP front controller', 'Common PHP web entry file.', 'inferred', path, 1,
                                cache.line_excerpt(path, 1, 5)))
    return out


def _match_line(lines: list[str], pattern: re.Pattern[str]) -> int | None:
    for index, line in enumerate(lines, start=1):
        if pattern.search(line):
            return index
    # Multiline patterns: search whole text with line mapping.
    text = '\n'.join(lines)
    match = pattern.search(text)
    if not match:
        return None
    return text.count('\n', 0, match.start()) + 1


def _line_in(cache: ContentCache, path: str, needle: str) -> int | None:
    cached = cache.get_text(path)
    if cached is None:
        return None
    for index, line in enumerate(cached.lines, start=1):
        if needle in line:
            return index
    return None


def entrypoints_payload(findings: list[Finding]) -> list[dict[str, Any]]:
    return [item.to_dict() for item in findings]
