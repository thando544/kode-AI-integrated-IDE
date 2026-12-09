"""Evidence-backed summaries of repository implementation conventions."""
from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import TypeGuard, cast

from .cache import ContentCache
from .scanner import ScanResult

_STYLE_CONFIGS = {
    '.editorconfig', '.prettierrc', '.prettierrc.json', '.prettierrc.yml',
    '.prettierrc.yaml', '.prettierrc.js', '.prettierrc.cjs', '.prettierrc.mjs',
    'prettier.config.js', 'prettier.config.cjs', 'prettier.config.mjs',
    'prettier.config.ts', 'ruff.toml', '.ruff.toml', '.flake8', '.pylintrc',
    'mypy.ini', '.clang-format', '.rustfmt.toml', 'rustfmt.toml',
    'eslint.config.js', 'eslint.config.cjs', 'eslint.config.mjs',
    'eslint.config.ts', '.eslintrc', '.eslintrc.js', '.eslintrc.cjs',
    '.eslintrc.json', '.eslintrc.yml', '.eslintrc.yaml',
}
_ARCHITECTURAL_CATEGORIES = {'controller', 'service', 'repository', 'worker', 'integration'}


def _is_string_key_dict(value: object) -> TypeGuard[dict[str, object]]:
    if not isinstance(value, dict):
        return False
    return all(isinstance(key, str) for key in cast(dict[object, object], value))


def _dict_records(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [
        item for item in cast(list[object], value)
        if _is_string_key_dict(item)
    ]


def analyze_conventions(
    scan: ScanResult,
    cache: ContentCache,
    architecture: Mapping[str, object],
    import_relationships: list[dict[str, object]],
) -> dict[str, object]:
    """Summarize measured conventions without promoting guesses to verified facts."""
    style_configs = [
        {
            'path': item.path,
            'status': 'verified',
            'evidence_scope': item.scope,
        }
        for item in scan.files
        if PurePosixPath(item.path).name.lower() in _STYLE_CONFIGS
        and item.skipped_reason is None
    ][:12]

    architecture_patterns: dict[str, list[dict[str, object]]] = {}
    for component in _dict_records(architecture.get('components')):
        category = component.get('category')
        if (
            not isinstance(category, str)
            or category not in _ARCHITECTURAL_CATEGORIES
            or component.get('evidence_scope') != 'production'
            or component.get('status') == 'unknown'
        ):
            continue
        architecture_patterns.setdefault(category, []).append(component)

    patterns: list[dict[str, object]] = []
    for category, items in sorted(architecture_patterns.items()):
        examples: list[dict[str, object]] = []
        for item in items[:3]:
            evidence_items = _dict_records(item.get('evidence'))
            evidence = evidence_items[0] if evidence_items else {}
            example: dict[str, object] = {
                'name': str(item.get('title') or '')[:100],
                'path': str(evidence.get('path') or '')[:160],
            }
            line = evidence.get('start_line')
            if isinstance(line, int):
                example['line'] = line
            examples.append(example)
        patterns.append({
            'name': category,
            'count': len(items),
            'status': 'inferred',
            'evidence_scope': 'production',
            'examples': examples,
        })

    imports_by_target: Counter[str] = Counter()
    for relation in import_relationships:
        if (
            relation.get('evidence_scope') == 'production'
            and relation.get('status') == 'verified'
        ):
            imports_by_target[str(relation.get('target') or '')] += 1

    python_records = sorted(
        (
            item for item in scan.files
            if item.kind == 'source'
            and item.language == 'Python'
            and item.scope == 'production'
            and item.skipped_reason is None
        ),
        key=lambda item: (-imports_by_target[item.path], item.path),
    )[:80]
    parsed_files = 0
    signature_count = 0
    annotated_count = 0
    signature_examples: list[dict[str, object]] = []
    for record in python_records:
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        try:
            tree = ast.parse(cached.text, filename=record.path)
        except SyntaxError:
            continue
        parsed_files += 1
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            args = [
                *node.args.posonlyargs,
                *node.args.args,
                *node.args.kwonlyargs,
            ]
            if node.args.vararg:
                args.append(node.args.vararg)
            if node.args.kwarg:
                args.append(node.args.kwarg)
            args = [arg for arg in args if arg.arg not in {'self', 'cls'}]
            is_annotated = node.returns is not None or any(arg.annotation is not None for arg in args)
            signature_count += 1
            annotated_count += int(is_annotated)
            if len(signature_examples) < 3 and cached.lines:
                line_number = node.lineno
                signature_examples.append({
                    'path': record.path,
                    'line': line_number,
                    'excerpt': cached.lines[line_number - 1].strip()[:140]
                    if line_number <= len(cached.lines) else '',
                    'annotated': is_annotated,
                    'evidence_scope': 'production',
                })

    language_profiles: list[dict[str, object]] = []
    if signature_count:
        language_profiles.append({
            'language': 'Python',
            'sampled_files': parsed_files,
            'sampled_signatures': signature_count,
            'annotated_signatures': annotated_count,
            'annotation_ratio': round(annotated_count / signature_count, 2),
            'status': 'inferred',
            'evidence_scope': 'production',
            'examples': signature_examples,
        })

    test_patterns = _test_patterns(scan, cache)
    return {
        'formatting_configs': style_configs,
        'architectural_patterns': patterns,
        'language_profiles': language_profiles,
        'test_patterns': test_patterns,
    }


def _test_patterns(scan: ScanResult, cache: ContentCache) -> list[dict[str, object]]:
    counts: Counter[str] = Counter()
    examples: dict[str, list[dict[str, object]]] = {}
    records = [
        item for item in scan.files
        if item.kind == 'test' and item.skipped_reason is None
    ][:80]
    for record in records:
        if record.language != 'Python':
            continue
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        try:
            tree = ast.parse(cached.text, filename=record.path)
        except SyntaxError:
            continue
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(
                    alias.name.split('.', 1)[0]
                    for alias in node.names
                    if alias.name.split('.', 1)[0] in {'pytest', 'unittest'}
                )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split('.', 1)[0]
                if root in {'pytest', 'unittest'}:
                    found.add(root)
        for pattern in found:
            counts[pattern] += 1
            if len(examples.setdefault(pattern, [])) < 3:
                examples[pattern].append({
                    'path': record.path,
                    'status': 'verified',
                    'evidence_scope': record.scope,
                })
    results: list[dict[str, object]] = []
    for name, count in sorted(counts.items()):
        results.append({
            'name': name,
            'files': count,
            'status': 'verified',
            'evidence_scope': 'test',
            'examples': examples[name],
        })
    return results
