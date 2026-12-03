"""Deterministic application entry-point candidates with evidence scopes."""
from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from .cache import ContentCache
from .classify import evidence_scope, is_meta_detection_line
from .manifests import ManifestInfo
from .scanner import ScanResult, files_of_kind
from .types import Evidence, EvidenceScope, Finding, Relationship

_MAIN_PY = re.compile(r'''if\s+__name__\s*==\s*['"]__main__['"]''')
_JAVA_MAIN = re.compile(r'public\s+static\s+void\s+main\s*\(')
_GO_MAIN = re.compile(r'^func\s+main\s*\(\s*\)', re.M)
_C_MAIN = re.compile(r'\bint\s+main\s*\(')
_SPRING_APP = re.compile(r'@SpringBootApplication\b')
_FASTAPI = re.compile(r'\b(FastAPI|Flask)\s*\(')
_DJANGO_MANAGE = re.compile(r'execute_from_command_line')
_EXPRESS = re.compile(r'\b(express|Router|createServer)\s*\(')
_LISTEN = re.compile(r'\.(listen|serve)\s*\(')
_PY_MODULE = re.compile(r'''(?:python3?|py)\s+-m\s+([A-Za-z_][\w.]*)''')
_FROM_APP_MAIN = re.compile(r'''from\s+\.app\s+import\s+main\b|from\s+([\w.]+)\.app\s+import\s+main\b''')
_CALL_MAIN = re.compile(r'''(?:raise\s+)?SystemExit\(\s*main\(\s*\)\s*\)|main\(\s*\)''')


def discover_entrypoints(
    scan: ScanResult,
    cache: ContentCache,
    manifests: list[ManifestInfo],
) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_from_manifests(manifests, cache))
    findings.extend(_from_source_patterns(scan, cache))
    findings.extend(_from_shell_launchers(scan, cache))
    return _dedupe(findings)


def discover_startup_relationships(
    scan: ScanResult,
    cache: ContentCache,
    entrypoints: list[Finding],
) -> list[Relationship]:
    """Verified launch-chain edges only (shell → module → app), never invented."""
    relationships: list[Relationship] = []
    by_path = {item.path: item for item in scan.files}

    for record in scan.files:
        if record.language != 'Shell' and not record.path.endswith('.sh'):
            continue
        if record.scope not in {'production', 'unknown'}:
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        for index, line in enumerate(cached.lines, start=1):
            match = _PY_MODULE.search(line)
            if not match:
                continue
            module = match.group(1)
            module_path = module.replace('.', '/') + '/__main__.py'
            package_init = module.replace('.', '/') + '/__init__.py'
            target = module_path if module_path in by_path else (package_init if package_init in by_path else module)
            status = 'verified' if module_path in by_path or package_init in by_path else 'inferred'
            relationships.append(Relationship(
                source=record.path,
                target=str(target),
                kind='launches',
                status=status,  # type: ignore[arg-type]
                evidence_scope=record.scope,
                evidence=[Evidence(
                    path=record.path, start_line=index, end_line=index, excerpt=line.strip()[:160],
                    status=status, scope=record.scope, method='shell_python_module',  # type: ignore[arg-type]
                )],
            ))

    for record in files_of_kind(scan, 'source'):
        if not record.path.endswith('__main__.py') or record.scope != 'production':
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        for index, line in enumerate(cached.lines, start=1):
            match = _FROM_APP_MAIN.search(line)
            if not match:
                continue
            package_dir = record.path.rsplit('/', 1)[0]
            app_path = f'{package_dir}/app.py' if package_dir else 'app.py'
            if app_path not in by_path:
                continue
            relationships.append(Relationship(
                source=record.path,
                target=app_path,
                kind='imports',
                status='verified',
                evidence_scope='production',
                evidence=[Evidence(
                    path=record.path, start_line=index, end_line=index, excerpt=line.strip()[:160],
                    status='verified', scope='production', method='package_main_import',
                )],
            ))
            # If app.py defines main() and __main__ calls it, add calls edge.
            app_cached = cache.get_text(app_path)
            if app_cached and re.search(r'^def\s+main\s*\(', app_cached.text, re.M):
                call_line = _match_line(cached.lines, _CALL_MAIN)
                relationships.append(Relationship(
                    source=record.path,
                    target=f'{app_path}:main',
                    kind='calls',
                    status='verified',
                    evidence_scope='production',
                    evidence=[Evidence(
                        path=record.path,
                        start_line=call_line or index,
                        end_line=call_line or index,
                        excerpt=(cached.lines[(call_line or index) - 1].strip() if cached.lines else line.strip())[:160],
                        status='verified', scope='production', method='package_main_call',
                    )],
                ))
    return relationships


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str]] = set()
    unique: list[Finding] = []
    for item in findings:
        key = (item.title, item.evidence[0].path if item.evidence else item.detail, item.evidence_scope)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _finding(
    title: str,
    detail: str,
    status: str,
    path: str,
    start: int | None,
    excerpt: str,
    *,
    method: str,
    scope: EvidenceScope | None = None,
) -> Finding:
    resolved = scope or evidence_scope(path)
    return Finding(
        title=title,
        detail=detail,
        status=status,  # type: ignore[arg-type]
        category='entrypoint',
        finding_type='entrypoint',
        evidence_scope=resolved,
        detection_method=method,
        evidence=[Evidence(
            path=path, start_line=start, end_line=start, excerpt=excerpt,
            status=status, scope=resolved, method=method,  # type: ignore[arg-type]
        )],
    )


def _from_manifests(manifests: list[ManifestInfo], cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    for manifest in manifests:
        scope = evidence_scope(manifest.path, 'manifest')
        name = manifest.path.rsplit('/', 1)[-1]
        if name == 'package.json':
            out.extend(_node_entries(manifest, cache, scope))
        elif name == 'pyproject.toml':
            out.extend(_pyproject_entries(manifest, cache, scope))
        elif name == 'Cargo.toml':
            out.extend(_cargo_entries(manifest, cache, scope))
        elif name == 'composer.json' and manifest.raw_summary.get('name'):
            cached = cache.get_text(manifest.path)
            if cached:
                try:
                    data = json.loads(cached.text)
                except json.JSONDecodeError:
                    continue
                autoload = (data.get('autoload') or {}).get('psr-4')
                if autoload:
                    out.append(_finding(
                        'PHP Composer package',
                        'Composer autoload present; web entry is often public/index.php.',
                        'inferred', manifest.path, None, 'autoload.psr-4',
                        method='composer_autoload', scope=scope,
                    ))
    return out


def _node_entries(manifest: ManifestInfo, cache: ContentCache, scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    summary = manifest.raw_summary
    for field in ('main', 'module'):
        value = summary.get(field)
        if isinstance(value, str) and value:
            out.append(_finding(
                f'Node {field} entry',
                f'package.json "{field}" points to {value}.',
                'verified', manifest.path, _line_in(cache, manifest.path, value), f'"{field}": "{value}"',
                method='package_json_field', scope=scope,
            ))
    bin_field = summary.get('bin')
    if isinstance(bin_field, str):
        out.append(_finding('Node bin entry', f'package.json bin → {bin_field}.', 'verified',
                            manifest.path, _line_in(cache, manifest.path, bin_field), bin_field,
                            method='package_json_bin', scope=scope))
    elif isinstance(bin_field, dict):
        for key, value in bin_field.items():
            out.append(_finding(f'Node bin:{key}', f'package.json bin.{key} → {value}.', 'verified',
                                manifest.path, _line_in(cache, manifest.path, str(value)), f'{key}: {value}',
                                method='package_json_bin', scope=scope))
    for script_name in ('start', 'dev', 'serve'):
        command = manifest.scripts.get(script_name)
        if command:
            out.append(_finding(
                f'npm script:{script_name}',
                f'Runnable script "{script_name}": {command}',
                'verified', manifest.path, _line_in(cache, manifest.path, script_name), command,
                method='package_json_script', scope=scope,
            ))
    return out


def _pyproject_entries(manifest: ManifestInfo, cache: ContentCache, scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    for name, target in manifest.scripts.items():
        out.append(_finding(
            f'Python script:{name}',
            f'pyproject script {name} = {target}',
            'verified', manifest.path, _line_in(cache, manifest.path, name), f'{name} = {target}',
            method='pyproject_script', scope=scope,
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
                    method='poetry_script', scope=scope,
                ))
    return out


def _cargo_entries(manifest: ManifestInfo, cache: ContentCache, scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    cached = cache.get_text(manifest.path)
    if cached is None:
        return out
    try:
        data = tomllib.loads(cached.text)
    except tomllib.TOMLDecodeError:
        return out
    package = data.get('package') or {}
    if package.get('name'):
        out.append(_finding(
            'Rust package',
            f'Cargo package "{package.get("name")}" — default binary is typically src/main.rs when present.',
            'inferred', manifest.path, _line_in(cache, manifest.path, 'name'), str(package.get('name')),
            method='cargo_package', scope=scope,
        ))
    for block in data.get('bin') or []:
        if isinstance(block, dict) and block.get('path'):
            out.append(_finding(
                f'Rust bin:{block.get("name", block["path"])}',
                f'Cargo [[bin]] path = {block["path"]}',
                'verified', manifest.path, _line_in(cache, manifest.path, block['path']), block['path'],
                method='cargo_bin', scope=scope,
            ))
    return out


def _from_shell_launchers(scan: ScanResult, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    for record in scan.files:
        if not (record.path.endswith('.sh') or record.language == 'Shell'):
            continue
        if record.scope not in {'production', 'unknown'}:
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        for index, line in enumerate(cached.lines, start=1):
            match = _PY_MODULE.search(line)
            if not match:
                continue
            module = match.group(1)
            out.append(_finding(
                f'Shell launches python -m {module}',
                f'{record.path} executes the Python package module {module}.',
                'verified', record.path, index, line.strip()[:160],
                method='shell_python_module', scope=record.scope,
            ))
    return out


def _from_source_patterns(scan: ScanResult, cache: ContentCache) -> list[Finding]:
    out: list[Finding] = []
    preferred_names = {
        'main.py', 'app.py', 'server.py', 'wsgi.py', 'asgi.py', 'manage.py', '__main__.py',
        'main.ts', 'main.js', 'index.ts', 'index.js', 'server.ts', 'server.js', 'app.ts', 'app.js',
        'main.go', 'main.rs', 'Program.cs', 'Application.java', 'Main.java', 'index.php',
    }
    # Only production source for application entry patterns. Tooling/test/fixture stay out of
    # production entry discovery (they may still appear if we later add scoped scans).
    source_files = [
        item for item in files_of_kind(scan, 'source')
        if item.skipped_reason is None and item.scope == 'production'
    ]
    ordered = sorted(
        source_files,
        key=lambda item: (0 if item.path.rsplit('/', 1)[-1] in preferred_names else 1, item.path),
    )
    inspected = 0
    for record in ordered:
        if inspected >= 120:
            break
        name = record.path.rsplit('/', 1)[-1]
        depth = record.path.count('/')
        if name not in preferred_names and depth > 3 and inspected > 40:
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        inspected += 1
        text = cached.text
        path = record.path
        scope = record.scope

        if name == 'manage.py' and _DJANGO_MANAGE.search(text):
            line = _match_line(cached.lines, _DJANGO_MANAGE)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Django manage.py', 'Django management entry point.', 'verified', path, line,
                                    cached.lines[line - 1].strip(), method='django_manage', scope=scope))
        if name == '__main__.py':
            out.append(_finding(
                'Python package __main__',
                'Package __main__.py is executed by python -m <package>.',
                'verified', path, 1, cache.line_excerpt(path, 1, 3) or '__main__.py',
                method='package_main_module', scope=scope,
            ))
        if _MAIN_PY.search(text):
            line = _match_line(cached.lines, _MAIN_PY)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Python __main__', 'Python module executable via __main__.', 'verified', path, line,
                                    cached.lines[line - 1].strip(), method='python_main_guard', scope=scope))
        if _FASTAPI.search(text):
            line = _match_line(cached.lines, _FASTAPI)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Python web app object', 'Flask/FastAPI application object constructed.', 'verified',
                                    path, line, cached.lines[line - 1].strip(), method='flask_fastapi_ctor', scope=scope))
        if name == 'main.rs' or path.endswith('/src/main.rs'):
            out.append(_finding('Rust main.rs', 'Rust binary crate entry file.', 'verified', path, 1,
                                cache.line_excerpt(path, 1, 3), method='rust_main_rs', scope=scope))
        if record.language == 'Go' and 'package main' in text and _GO_MAIN.search(text):
            line = _match_line(cached.lines, _GO_MAIN)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Go main', 'Go package main with func main.', 'verified', path, line,
                                    cached.lines[line - 1].strip(), method='go_main', scope=scope))
        if record.language in {'C', 'C++', 'C/C++ header'} and _C_MAIN.search(text):
            line = _match_line(cached.lines, _C_MAIN)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('C/C++ main', 'C/C++ int main present.', 'verified', path, line,
                                    cached.lines[line - 1].strip(), method='c_main', scope=scope))
        if _JAVA_MAIN.search(text):
            line = _match_line(cached.lines, _JAVA_MAIN)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Java main', 'Java public static void main.', 'verified', path, line,
                                    cached.lines[line - 1].strip(), method='java_main', scope=scope))
        # Spring Boot only counts in Java/Kotlin sources, never from detector string literals.
        if record.language in {'Java', 'Kotlin'} and _SPRING_APP.search(text):
            line = _match_line(cached.lines, _SPRING_APP)
            if line and not is_meta_detection_line(cached.lines[line - 1]):
                out.append(_finding('Spring Boot application', '@SpringBootApplication entry class.', 'verified',
                                    path, line, cached.lines[line - 1].strip(),
                                    method='spring_boot_annotation', scope=scope))
        if record.language in {'JavaScript', 'TypeScript'} and (_EXPRESS.search(text) or _LISTEN.search(text)):
            if name in preferred_names or _LISTEN.search(text):
                line = _match_line(cached.lines, _LISTEN) or _match_line(cached.lines, _EXPRESS)
                if line and not is_meta_detection_line(cached.lines[line - 1]):
                    out.append(_finding('Node HTTP server', 'HTTP listen/server bootstrap pattern found.', 'inferred',
                                        path, line, cached.lines[line - 1].strip(),
                                        method='node_listen', scope=scope))
        if name == 'index.php' or path.endswith('/public/index.php'):
            out.append(_finding('PHP front controller', 'Common PHP web entry file.', 'inferred', path, 1,
                                cache.line_excerpt(path, 1, 5), method='php_index', scope=scope))
    return out


def _match_line(lines: list[str], pattern: re.Pattern[str]) -> int | None:
    for index, line in enumerate(lines, start=1):
        if pattern.search(line) and not is_meta_detection_line(line):
            return index
    text = '\n'.join(lines)
    for match in pattern.finditer(text):
        line_no = text.count('\n', 0, match.start()) + 1
        if 0 < line_no <= len(lines) and not is_meta_detection_line(lines[line_no - 1]):
            return line_no
    return None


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
