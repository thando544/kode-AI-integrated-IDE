"""Import and package dependency extraction with verification status."""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .cache import ContentCache
from .classify import evidence_scope
from .manifests import ManifestInfo
from .scanner import ScanResult, files_of_kind
from .types import Evidence, Relationship

_PY_IMPORT = re.compile(r'^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))', re.M)
_JS_IMPORT = re.compile(
    r'''(?:import\s+(?:[^'"]+\s+from\s+)?|export\s+[^'"]*\s+from\s+|require\s*\(\s*)['"]([^'"]+)['"]''',
)
_GO_IMPORT = re.compile(r'^\s*import\s+(?:\((.*?)\)|"([^"]+)")', re.S | re.M)
_JAVA_IMPORT = re.compile(r'^\s*import\s+([\w.]+)\s*;', re.M)
_RUST_USE = re.compile(r'^\s*use\s+([\w:]+)', re.M)
_PHP_USE = re.compile(r'^\s*use\s+([\w\\]+)\s*;', re.M)

MAX_SOURCE_FILES = 200
MAX_RELATIONSHIPS = 300


def package_dependencies(manifests: list[ManifestInfo]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for manifest in manifests:
        scope = evidence_scope(manifest.path, 'manifest')
        for dep in manifest.dependencies[:60]:
            rows.append({
                'ecosystem': manifest.ecosystem,
                'manifest': manifest.path,
                'name': dep['name'],
                'version': dep.get('version', ''),
                'section': dep.get('section', ''),
                'status': 'verified',
                'evidence_scope': scope,
            })
    return rows


def import_relationships(
    scan: ScanResult,
    cache: ContentCache,
) -> tuple[list[Relationship], dict[str, Any]]:
    """Map relative imports to files when resolvable; otherwise mark unknown/inferred.

    Returns ``(relationships, analysis_meta)`` where meta records eligibility counts and
    whether file/relationship caps actually stopped or omitted work.
    """
    by_path = {item.path: item for item in scan.files if item.kind in {'source', 'test'}}
    relationships: list[Relationship] = []
    eligible = [
        item for item in files_of_kind(scan, 'source', 'test')
        if item.skipped_reason is None and item.scope != 'tooling'
    ]
    eligible = sorted(eligible, key=lambda item: (item.kind != 'source', item.path))
    eligible_count = len(eligible)
    file_cap_hit = eligible_count > MAX_SOURCE_FILES
    selected = eligible[:MAX_SOURCE_FILES]
    examined_count = 0
    relationship_cap_hit = False

    for index, record in enumerate(selected):
        examined_count += 1
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        language = record.language or ''
        scope = record.scope
        if language == 'Python':
            relationships.extend(_python_imports(record.path, cached.lines, by_path, scope))
        elif language in {'JavaScript', 'TypeScript'}:
            relationships.extend(_js_imports(record.path, cached.text, cached.lines, by_path, scope))
        elif language == 'Go':
            relationships.extend(_go_imports(record.path, cached.text, by_path, scope))
        elif language in {'Java', 'Kotlin'}:
            relationships.extend(_java_imports(record.path, cached.lines, scope))
        elif language == 'Rust':
            relationships.extend(_rust_imports(record.path, cached.lines, scope))
        elif language == 'PHP':
            relationships.extend(_php_imports(record.path, cached.lines, scope))
        if len(relationships) >= MAX_RELATIONSHIPS:
            # Cap hit only when further selected files remain or this batch overshot.
            if index + 1 < len(selected) or len(relationships) > MAX_RELATIONSHIPS:
                relationship_cap_hit = True
            break

    if len(relationships) > MAX_RELATIONSHIPS:
        relationship_cap_hit = True
    relationships = relationships[:MAX_RELATIONSHIPS]
    meta = {
        'eligible_files': eligible_count,
        'examined_files': examined_count,
        'file_cap_hit': file_cap_hit,
        'file_limit': MAX_SOURCE_FILES,
        'relationship_cap_hit': relationship_cap_hit,
        'relationship_limit': MAX_RELATIONSHIPS,
        'relationship_count': len(relationships),
    }
    return relationships, meta


def _evidence(path: str, line: int | None, excerpt: str, status: str, scope: str) -> Evidence:
    return Evidence(
        path=path, start_line=line, end_line=line, excerpt=excerpt[:160],
        status=status, scope=scope, method='import_statement',  # type: ignore[arg-type]
    )


def _python_imports(path: str, lines: list[str], by_path: dict[str, Any], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for index, line in enumerate(lines, start=1):
        match = _PY_IMPORT.match(line)
        if not match:
            continue
        module = (match.group(1) or match.group(2) or '').split(',')[0].strip()
        if not module or module.startswith('__'):
            continue
        target, status = _resolve_python(path, module, by_path)
        out.append(Relationship(
            source=path, target=target or module, kind='imports', status=status,  # type: ignore[arg-type]
            evidence_scope=scope,  # type: ignore[arg-type]
            evidence=[_evidence(path, index, line.strip(), status, scope)],
        ))
    return out


def _resolve_python(source: str, module: str, by_path: dict[str, Any]) -> tuple[str | None, str]:
    if module.startswith('.'):
        # Relative import — resolve against package directory.
        base = PurePosixPath(source).parent
        dots = len(module) - len(module.lstrip('.'))
        for _ in range(dots - 1):
            base = base.parent
        remainder = module.lstrip('.').replace('.', '/')
        candidates = []
        if remainder:
            candidates = [f'{base}/{remainder}.py', f'{base}/{remainder}/__init__.py']
        else:
            candidates = [f'{base}/__init__.py']
        for candidate in candidates:
            normalized = str(PurePosixPath(candidate))
            if normalized in by_path:
                return normalized, 'verified'
        return module, 'unknown'
    # Absolute: try project-relative module path heuristics.
    rel = module.replace('.', '/')
    for candidate in (f'{rel}.py', f'{rel}/__init__.py', f'src/{rel}.py', f'src/{rel}/__init__.py'):
        if candidate in by_path:
            return candidate, 'verified'
    # Stdlib / third-party.
    return module, 'inferred'


def _js_imports(path: str, text: str, lines: list[str], by_path: dict[str, Any], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for match in _JS_IMPORT.finditer(text):
        spec = match.group(1)
        line_no = text.count('\n', 0, match.start()) + 1
        excerpt = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else spec
        if spec.startswith('.'):
            target, status = _resolve_relative_js(path, spec, by_path)
            out.append(Relationship(
                source=path, target=target or spec, kind='imports', status=status,  # type: ignore[arg-type]
                evidence_scope=scope,  # type: ignore[arg-type]
                evidence=[_evidence(path, line_no, excerpt, status, scope)],
            ))
        else:
            out.append(Relationship(
                source=path, target=spec, kind='imports', status='inferred',
                evidence_scope=scope,  # type: ignore[arg-type]
                evidence=[_evidence(path, line_no, excerpt, 'inferred', scope)],
            ))
    return out


def _resolve_relative_js(source: str, spec: str, by_path: dict[str, Any]) -> tuple[str | None, str]:
    base = PurePosixPath(source).parent
    joined = PurePosixPath(base) / spec
    candidates = [
        str(joined),
        str(joined) + '.ts', str(joined) + '.tsx', str(joined) + '.js', str(joined) + '.jsx',
        str(joined / 'index.ts'), str(joined / 'index.js'), str(joined / 'index.tsx'),
    ]
    for candidate in candidates:
        normalized = str(PurePosixPath(candidate))
        if normalized in by_path:
            return normalized, 'verified'
    return spec, 'unknown'


def _go_imports(path: str, text: str, by_path: dict[str, Any], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for match in re.finditer(r'"([^"]+)"', text):
        line_start = text.rfind('\n', 0, match.start()) + 1
        line = text[line_start:text.find('\n', match.start())]
        if 'import' not in text[max(0, line_start - 40):match.start()] and not line.strip().startswith('"'):
            continue
        if 'import' not in text[max(0, match.start() - 200):match.start()] and 'import' not in line:
            window = text[max(0, match.start() - 120):match.start()]
            if 'import' not in window:
                continue
        mod = match.group(1)
        line_no = text.count('\n', 0, match.start()) + 1
        out.append(Relationship(
            source=path, target=mod, kind='imports', status='inferred',
            evidence_scope=scope,  # type: ignore[arg-type]
            evidence=[_evidence(path, line_no, line.strip()[:160], 'inferred', scope)],
        ))
    return out[:40]


def _java_imports(path: str, lines: list[str], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for index, line in enumerate(lines, start=1):
        match = _JAVA_IMPORT.match(line)
        if not match:
            continue
        out.append(Relationship(
            source=path, target=match.group(1), kind='imports', status='inferred',
            evidence_scope=scope,  # type: ignore[arg-type]
            evidence=[_evidence(path, index, line.strip(), 'inferred', scope)],
        ))
    return out


def _rust_imports(path: str, lines: list[str], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for index, line in enumerate(lines, start=1):
        match = _RUST_USE.match(line)
        if not match:
            continue
        target = match.group(1)
        status = 'verified' if target.startswith('crate::') else 'inferred'
        out.append(Relationship(
            source=path, target=target, kind='imports', status=status,  # type: ignore[arg-type]
            evidence_scope=scope,  # type: ignore[arg-type]
            evidence=[_evidence(path, index, line.strip(), status, scope)],
        ))
    return out


def _php_imports(path: str, lines: list[str], scope: str) -> list[Relationship]:
    out: list[Relationship] = []
    for index, line in enumerate(lines, start=1):
        match = _PHP_USE.match(line)
        if not match:
            continue
        out.append(Relationship(
            source=path, target=match.group(1), kind='imports', status='inferred',
            evidence_scope=scope,  # type: ignore[arg-type]
            evidence=[_evidence(path, index, line.strip(), 'inferred', scope)],
        ))
    return out
