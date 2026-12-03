"""Deterministic language and file-kind classification from names and paths."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from .types import EvidenceScope, FileKind

LANGUAGES: dict[str, str] = {
    '.py': 'Python', '.pyi': 'Python', '.ts': 'TypeScript', '.tsx': 'TypeScript',
    '.js': 'JavaScript', '.jsx': 'JavaScript', '.mjs': 'JavaScript', '.cjs': 'JavaScript',
    '.java': 'Java', '.kt': 'Kotlin', '.kts': 'Kotlin', '.cs': 'C#',
    '.c': 'C', '.h': 'C/C++ header', '.cpp': 'C++', '.cc': 'C++', '.cxx': 'C++', '.hpp': 'C++',
    '.go': 'Go', '.rs': 'Rust', '.rb': 'Ruby', '.php': 'PHP', '.swift': 'Swift',
    '.sh': 'Shell', '.bash': 'Shell', '.zsh': 'Shell', '.sql': 'SQL',
    '.html': 'HTML', '.htm': 'HTML', '.css': 'CSS', '.scss': 'CSS', '.md': 'Markdown',
    '.json': 'JSON', '.yaml': 'YAML', '.yml': 'YAML', '.toml': 'TOML', '.xml': 'XML',
}

MANIFEST_NAMES = frozenset({
    'package.json', 'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'bun.lockb',
    'pyproject.toml', 'requirements.txt', 'requirements-dev.txt', 'Pipfile', 'Pipfile.lock',
    'setup.py', 'setup.cfg', 'poetry.lock', 'Cargo.toml', 'Cargo.lock', 'go.mod', 'go.sum',
    'pom.xml', 'build.gradle', 'build.gradle.kts', 'settings.gradle', 'settings.gradle.kts',
    'composer.json', 'composer.lock', 'Gemfile', 'Gemfile.lock', 'CMakeLists.txt', 'Makefile',
    'makefile', 'meson.build', 'tsconfig.json', 'jsconfig.json',
})

CONFIG_NAMES = frozenset({
    '.editorconfig', '.gitignore', '.gitattributes', '.dockerignore', 'Dockerfile', 'dockerfile',
    'docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml',
    '.eslintrc', '.eslintrc.js', '.eslintrc.cjs', '.eslintrc.json', 'eslint.config.js',
    'eslint.config.mjs', '.prettierrc', 'prettier.config.js', 'babel.config.js', 'vite.config.js',
    'vite.config.ts', 'webpack.config.js', 'next.config.js', 'next.config.mjs', 'nuxt.config.ts',
    'svelte.config.js', 'astro.config.mjs', 'tailwind.config.js', 'jest.config.js', 'vitest.config.ts',
    'pytest.ini', 'tox.ini', 'mypy.ini', '.flake8', 'ruff.toml', '.python-version',
    'application.properties', 'application.yml', 'application.yaml', 'settings.py', 'manage.py',
    'Cargo.toml', 'go.mod', 'phpunit.xml', 'phpunit.xml.dist',
})

DOC_NAMES = frozenset({
    'readme', 'readme.md', 'readme.rst', 'readme.txt', 'changelog', 'changelog.md',
    'contributing', 'contributing.md', 'license', 'license.md', 'license.txt', 'authors',
    'security.md', 'code_of_conduct.md',
})

BUILD_NAMES = frozenset({
    'makefile', 'cmakelists.txt', 'build.gradle', 'build.gradle.kts', 'pom.xml',
    'dockerfile', 'justfile', 'taskfile.yml', 'earthfile',
})

DEPLOY_NAMES = frozenset({
    'docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml',
    'procfile', 'fly.toml', 'vercel.json', 'netlify.toml', 'render.yaml', 'heroku.yml',
    'cloudbuild.yaml', 'skaffold.yaml',
})

BINARY_SUFFIXES = frozenset({
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.bmp', '.svg', '.pdf', '.zip', '.gz',
    '.tar', '.tgz', '.bz2', '.xz', '.7z', '.rar', '.woff', '.woff2', '.ttf', '.otf', '.eot',
    '.mp3', '.mp4', '.wav', '.avi', '.mov', '.webm', '.class', '.jar', '.war', '.o', '.a',
    '.so', '.dylib', '.dll', '.exe', '.bin', '.wasm', '.pyc', '.pyo', '.lockb',
})

GENERATED_SUFFIXES = frozenset({'.min.js', '.min.css', '.map', '.generated.go', '.pb.go', '.pb.ts'})
ASSET_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.svg', '.woff', '.woff2', '.ttf'})

TEST_DIR_PARTS = frozenset({'test', 'tests', 'testing', '__tests__', 'spec', 'specs'})
MIGRATION_DIR_PARTS = frozenset({'migrations', 'migrate', 'alembic', 'flyway', 'liquibase'})
GENERATED_DIR_PARTS = frozenset({'generated', 'gen', '__generated__', 'dist', 'build', 'out', 'target', 'coverage'})


_META_LINE = re.compile(
    r"""(?:re\.compile\s*\(|Pattern\s*\[|^\s*[A-Z_]*(?:PATTERN|PATTERNS|SIGNAL|ROUTE)s?\s*=)"""
)


def language_for(path: str) -> str | None:
    name = PurePosixPath(path).name.lower()
    lower = path.lower()
    for suffix in sorted(LANGUAGES, key=len, reverse=True):
        if lower.endswith(suffix):
            return LANGUAGES[suffix]
    if name in ('makefile', 'dockerfile', 'procfile', 'justfile'):
        return 'Shell' if name != 'dockerfile' else 'Dockerfile'
    return None


def classify_file(path: str, *, is_secret: bool = False, is_binary_hint: bool = False) -> tuple[FileKind, str | None]:
    """Return (kind, language). Deterministic from path only (plus secret/binary hints)."""
    pure = PurePosixPath(path)
    name = pure.name
    lower_name = name.lower()
    parts = {part.lower() for part in pure.parts[:-1]}
    language = language_for(path)

    if is_secret:
        return 'secret', language
    if is_binary_hint or pure.suffix.lower() in BINARY_SUFFIXES:
        kind: FileKind = 'asset' if pure.suffix.lower() in ASSET_SUFFIXES else 'binary'
        return kind, None
    if any(part in GENERATED_DIR_PARTS for part in parts) or any(lower_name.endswith(s) for s in GENERATED_SUFFIXES):
        return 'generated', language
    if lower_name in MANIFEST_NAMES or lower_name.endswith('.lock'):
        return 'manifest', language or 'JSON'
    # Documentation before test-dir heuristics so benchmark markdown is not scanned as code.
    if (
        lower_name in DOC_NAMES
        or lower_name.startswith('readme')
        or pure.suffix.lower() in {'.md', '.rst', '.adoc'}
    ):
        return 'documentation', language or 'Markdown'
    if lower_name in DEPLOY_NAMES or 'deploy' in parts or 'k8s' in parts or 'helm' in parts or '.github' in parts:
        if lower_name.endswith(('.yml', '.yaml')) or lower_name in DEPLOY_NAMES or 'workflows' in parts:
            return 'deployment', language
    if lower_name in BUILD_NAMES or lower_name in CONFIG_NAMES:
        return 'config' if lower_name in CONFIG_NAMES and lower_name not in BUILD_NAMES else 'build', language
    if lower_name in CONFIG_NAMES or pure.suffix.lower() in {'.ini', '.cfg', '.conf', '.properties'}:
        return 'config', language
    if any(part in MIGRATION_DIR_PARTS for part in parts) or 'migration' in lower_name:
        return 'migration', language
    if (
        'fixture' in lower_name
        or 'fixtures' in parts
        or lower_name.endswith('_fixtures.py')
        or lower_name.endswith('_fixture.py')
    ):
        return 'test', language
    if (
        any(part in TEST_DIR_PARTS for part in parts)
        or lower_name.startswith('test_')
        or lower_name.endswith(('_test.py', '_test.go', '_test.rs', '.test.js', '.test.ts', '.test.tsx',
                               '.spec.js', '.spec.ts', '.spec.tsx', 'tests.py'))
        or lower_name.endswith('test.java')
        or (lower_name.startswith('test') and pure.suffix.lower() in {'.java', '.kt'})
    ):
        return 'test', language
    if language in {
        'Python', 'TypeScript', 'JavaScript', 'Java', 'Kotlin', 'C#', 'C', 'C++', 'Go', 'Rust',
        'Ruby', 'PHP', 'Swift', 'SQL', 'Shell',
    } or pure.suffix.lower() in {'.h', '.hpp'}:
        return 'source', language
    return 'other', language


def evidence_scope(path: str, kind: FileKind | None = None) -> EvidenceScope:
    """Classify where a path sits for evidence purposes. Never upgrade scopes later."""
    pure = PurePosixPath(path)
    parts = [part.lower() for part in pure.parts]
    name = pure.name.lower()
    resolved_kind = kind or classify_file(path)[0]

    if resolved_kind == 'generated' or any(part in GENERATED_DIR_PARTS for part in parts[:-1]):
        return 'generated'
    if resolved_kind == 'documentation' or pure.suffix.lower() in {'.md', '.rst', '.adoc'}:
        return 'documentation'
    if (
        'fixture' in name
        or 'fixtures' in parts
        or name.endswith('_fixtures.py')
        or name.endswith('_fixture.py')
    ):
        return 'fixture'
    if resolved_kind == 'test' or any(part in TEST_DIR_PARTS for part in parts[:-1]) or name.startswith('test_'):
        return 'test'
    # Analyser / helper code that contains detection patterns must not prove app tech.
    if parts[:2] == ['kodex_ide', 'intelligence'] or parts[:1] == ['tools']:
        return 'tooling'
    if resolved_kind in {'source', 'manifest', 'config', 'build', 'deployment', 'migration'}:
        return 'production'
    if resolved_kind in {'asset', 'binary', 'secret', 'other'}:
        return 'unknown'
    return 'unknown'


def is_meta_detection_line(line: str) -> bool:
    """True when a match is the analyser defining a detector, not application code."""
    stripped = line.strip()
    if not stripped or stripped.startswith('#'):
        return True
    if _META_LINE.search(stripped):
        return True
    if 're.compile' in stripped:
        return True
    # Assignments of raw/regex strings that only exist to detect frameworks.
    if re.search(r'''=\s*[rf]?['"].*@(?:SpringBootApplication|app\.|GetMapping)''', stripped):
        return True
    if re.search(r'''['"](?:sqlalchemy|alembic|fastapi|express)['"]''', stripped) and (
        'PATTERNS' in stripped or stripped.startswith('_') or 'framework' in stripped.lower()
    ):
        return True
    return False


PRODUCTION_SCOPES = frozenset({'production'})
NON_PRODUCTION_SCOPES = frozenset({'test', 'fixture', 'documentation', 'tooling', 'generated'})
