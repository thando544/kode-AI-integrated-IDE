"""Parse dependency and project manifests. Deterministic; never executes scripts."""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree

from .cache import ContentCache
from .classify import evidence_scope
from .scanner import ScanResult, files_of_kind
from .types import Evidence, Finding


@dataclass
class ManifestInfo:
    path: str
    ecosystem: str
    package_managers: list[str] = field(default_factory=list)
    frameworks: list[Finding] = field(default_factory=list)
    dependencies: list[dict[str, Any]] = field(default_factory=list)
    scripts: dict[str, str] = field(default_factory=dict)
    raw_summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            'path': self.path,
            'ecosystem': self.ecosystem,
            'package_managers': self.package_managers,
            'frameworks': [item.to_dict() for item in self.frameworks],
            'dependencies': self.dependencies[:80],
            'dependency_count': len(self.dependencies),
            'scripts': self.scripts,
            'summary': self.raw_summary,
        }


_NODE_FRAMEWORKS = {
    'next': 'Next.js', 'nuxt': 'Nuxt', 'react': 'React', 'vue': 'Vue', 'svelte': 'Svelte',
    'express': 'Express', 'fastify': 'Fastify', 'nestjs': 'NestJS', '@nestjs/core': 'NestJS',
    'koa': 'Koa', 'hono': 'Hono', 'electron': 'Electron', 'vite': 'Vite',
}
_PY_FRAMEWORKS = {
    'django': 'Django', 'flask': 'Flask', 'fastapi': 'FastAPI', 'starlette': 'Starlette',
    'tornado': 'Tornado', 'celery': 'Celery', 'sqlalchemy': 'SQLAlchemy', 'pytest': 'pytest',
}
_JAVA_FRAMEWORKS = {
    'spring-boot': 'Spring Boot', 'spring-web': 'Spring Web', 'quarkus': 'Quarkus',
    'micronaut': 'Micronaut',
}


def discover_manifests(scan: ScanResult, cache: ContentCache) -> list[ManifestInfo]:
    found: list[ManifestInfo] = []
    candidates = [item.path for item in files_of_kind(scan, 'manifest', 'config', 'build') if _interesting(item.path)]
    # Also pick well-known names even if classified as config/build.
    known = {
        'package.json', 'pyproject.toml', 'requirements.txt', 'setup.py', 'Pipfile',
        'Cargo.toml', 'go.mod', 'pom.xml', 'build.gradle', 'build.gradle.kts', 'composer.json',
        'Gemfile', 'CMakeLists.txt',
    }
    for record in scan.files:
        name = record.path.rsplit('/', 1)[-1]
        if name in known and record.path not in candidates:
            candidates.append(record.path)
    for path in sorted(set(candidates)):
        info = parse_manifest(path, cache)
        if info is not None:
            found.append(info)
    return found


def _interesting(path: str) -> bool:
    name = path.rsplit('/', 1)[-1]
    return name in {
        'package.json', 'pyproject.toml', 'requirements.txt', 'setup.py', 'Pipfile',
        'Cargo.toml', 'go.mod', 'pom.xml', 'build.gradle', 'build.gradle.kts', 'composer.json',
        'Gemfile', 'CMakeLists.txt', 'tsconfig.json',
    }


def parse_manifest(path: str, cache: ContentCache) -> ManifestInfo | None:
    cached = cache.get_text(path)
    if cached is None:
        return None
    name = path.rsplit('/', 1)[-1]
    try:
        if name == 'package.json':
            return _parse_package_json(path, cached.text)
        if name == 'pyproject.toml':
            return _parse_pyproject(path, cached.text)
        if name.startswith('requirements') and name.endswith('.txt'):
            return _parse_requirements(path, cached.text)
        if name == 'Cargo.toml':
            return _parse_cargo(path, cached.text)
        if name == 'go.mod':
            return _parse_gomod(path, cached.text)
        if name == 'pom.xml':
            return _parse_pom(path, cached.text)
        if name in {'build.gradle', 'build.gradle.kts'}:
            return _parse_gradle(path, cached.text)
        if name == 'composer.json':
            return _parse_composer(path, cached.text)
        if name == 'CMakeLists.txt':
            return ManifestInfo(path=path, ecosystem='C/C++', package_managers=['CMake'],
                                raw_summary={'has_cmake': True})
        if name == 'Pipfile':
            return ManifestInfo(path=path, ecosystem='Python', package_managers=['pipenv'])
        if name == 'Gemfile':
            return ManifestInfo(path=path, ecosystem='Ruby', package_managers=['bundler'])
        if name == 'tsconfig.json':
            return ManifestInfo(path=path, ecosystem='TypeScript', package_managers=[],
                                raw_summary={'typescript': True})
    except (ValueError, KeyError, tomllib.TOMLDecodeError, json.JSONDecodeError, ElementTree.ParseError):
        return ManifestInfo(path=path, ecosystem='unknown', raw_summary={'parse_error': True})
    return None


def _dep(name: str, version: str, section: str) -> dict[str, Any]:
    return {'name': name, 'version': version, 'section': section}


def _framework_finding(title: str, path: str, excerpt: str, line: int | None = None) -> Finding:
    scope = evidence_scope(path, 'manifest')
    return Finding(
        title=title,
        detail=f'Declared dependency indicating {title}.',
        status='verified',
        category='framework',
        finding_type='framework',
        evidence_scope=scope,
        detection_method='manifest_dependency',
        evidence=[Evidence(
            path=path, start_line=line, end_line=line, excerpt=excerpt,
            status='verified', scope=scope, method='manifest_dependency',
        )],
    )


def _line_of(text: str, needle: str) -> int | None:
    for index, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return index
    return None


def _parse_package_json(path: str, text: str) -> ManifestInfo:
    data = json.loads(text)
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    for section in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies'):
        block = data.get(section) or {}
        if isinstance(block, dict):
            for name, version in block.items():
                deps.append(_dep(str(name), str(version), section))
                key = str(name).lower()
                if key in _NODE_FRAMEWORKS:
                    frameworks.append(_framework_finding(
                        _NODE_FRAMEWORKS[key], path, f'"{name}": "{version}"', _line_of(text, f'"{name}"'),
                    ))
    scripts = {str(k): str(v) for k, v in (data.get('scripts') or {}).items()} if isinstance(data.get('scripts'), dict) else {}
    managers = ['npm']
    return ManifestInfo(
        path=path, ecosystem='Node.js', package_managers=managers, frameworks=frameworks,
        dependencies=deps, scripts=scripts,
        raw_summary={
            'name': data.get('name'), 'version': data.get('version'),
            'main': data.get('main'), 'module': data.get('module'), 'type': data.get('type'),
            'bin': data.get('bin'),
        },
    )


def _parse_pyproject(path: str, text: str) -> ManifestInfo:
    data = tomllib.loads(text)
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    project = data.get('project') or {}
    for item in project.get('dependencies') or []:
        name = re.split(r'[<>=~\[]', str(item), maxsplit=1)[0].strip()
        deps.append(_dep(name, str(item), 'project.dependencies'))
        if name.lower() in _PY_FRAMEWORKS:
            frameworks.append(_framework_finding(
                _PY_FRAMEWORKS[name.lower()], path, str(item), _line_of(text, name),
            ))
    optional = project.get('optional-dependencies') or {}
    if isinstance(optional, dict):
        for section, items in optional.items():
            for item in items or []:
                name = re.split(r'[<>=~\[]', str(item), maxsplit=1)[0].strip()
                deps.append(_dep(name, str(item), f'optional.{section}'))
    poetry = (data.get('tool') or {}).get('poetry') or {}
    for name, version in (poetry.get('dependencies') or {}).items():
        if name == 'python':
            continue
        deps.append(_dep(str(name), str(version), 'poetry.dependencies'))
        if str(name).lower() in _PY_FRAMEWORKS:
            frameworks.append(_framework_finding(
                _PY_FRAMEWORKS[str(name).lower()], path, f'{name} = {version}', _line_of(text, str(name)),
            ))
    scripts = {}
    if isinstance(project.get('scripts'), dict):
        scripts = {str(k): str(v) for k, v in project['scripts'].items()}
    poetry_scripts = poetry.get('scripts') or {}
    if not scripts and isinstance(poetry_scripts, dict):
        scripts = {str(k): str(v) for k, v in poetry_scripts.items()}
    managers = ['pip']
    if poetry:
        managers = ['poetry']
    return ManifestInfo(
        path=path, ecosystem='Python', package_managers=managers, frameworks=frameworks,
        dependencies=deps, scripts=scripts,
        raw_summary={'name': project.get('name') or poetry.get('name'), 'requires-python': project.get('requires-python')},
    )


def _parse_requirements(path: str, text: str) -> ManifestInfo:
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    for index, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith('#') or line.startswith('-'):
            continue
        name = re.split(r'[<>=~\[]', line, maxsplit=1)[0].strip()
        deps.append(_dep(name, line, 'requirements'))
        if name.lower() in _PY_FRAMEWORKS:
            frameworks.append(_framework_finding(_PY_FRAMEWORKS[name.lower()], path, line, index))
    return ManifestInfo(path=path, ecosystem='Python', package_managers=['pip'], frameworks=frameworks, dependencies=deps)


def _parse_cargo(path: str, text: str) -> ManifestInfo:
    data = tomllib.loads(text)
    deps: list[dict[str, Any]] = []
    for section in ('dependencies', 'dev-dependencies', 'build-dependencies'):
        block = data.get(section) or {}
        if isinstance(block, dict):
            for name, version in block.items():
                deps.append(_dep(str(name), str(version), section))
    package = data.get('package') or {}
    frameworks: list[Finding] = []
    names = {d['name'].lower() for d in deps}
    if 'actix-web' in names:
        frameworks.append(_framework_finding('Actix Web', path, 'actix-web', _line_of(text, 'actix-web')))
    if 'axum' in names:
        frameworks.append(_framework_finding('Axum', path, 'axum', _line_of(text, 'axum')))
    if 'rocket' in names:
        frameworks.append(_framework_finding('Rocket', path, 'rocket', _line_of(text, 'rocket')))
    return ManifestInfo(
        path=path, ecosystem='Rust', package_managers=['cargo'], frameworks=frameworks, dependencies=deps,
        raw_summary={'name': package.get('name'), 'version': package.get('version')},
    )


def _parse_gomod(path: str, text: str) -> ManifestInfo:
    module = ''
    deps: list[dict[str, Any]] = []
    for index, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line.startswith('module '):
            module = line.split(None, 1)[1]
        elif line and not line.startswith('go ') and not line.startswith('//') and ' ' in line and not line.startswith(')'):
            parts = line.split()
            if len(parts) >= 2 and not parts[0] in {'require', 'replace', 'exclude'}:
                deps.append(_dep(parts[0], parts[1], 'require'))
            elif line.startswith('require ') and len(parts) >= 3:
                deps.append(_dep(parts[1], parts[2], 'require'))
    frameworks: list[Finding] = []
    joined = text.lower()
    if 'github.com/gin-gonic/gin' in joined:
        frameworks.append(_framework_finding('Gin', path, 'gin-gonic/gin', _line_of(text, 'gin-gonic')))
    if 'github.com/labstack/echo' in joined:
        frameworks.append(_framework_finding('Echo', path, 'labstack/echo', _line_of(text, 'labstack/echo')))
    return ManifestInfo(
        path=path, ecosystem='Go', package_managers=['go modules'], frameworks=frameworks, dependencies=deps,
        raw_summary={'module': module},
    )


def _parse_pom(path: str, text: str) -> ManifestInfo:
    root = ElementTree.fromstring(text)
    ns = ''
    if root.tag.startswith('{'):
        ns = root.tag.split('}')[0] + '}'
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    for dep in root.findall(f'.//{ns}dependency'):
        group = (dep.findtext(f'{ns}groupId') or '').strip()
        artifact = (dep.findtext(f'{ns}artifactId') or '').strip()
        version = (dep.findtext(f'{ns}version') or '').strip()
        if not artifact:
            continue
        deps.append(_dep(f'{group}:{artifact}' if group else artifact, version, 'dependency'))
        blob = f'{group}:{artifact}'.lower()
        for key, title in _JAVA_FRAMEWORKS.items():
            if key in blob:
                frameworks.append(_framework_finding(title, path, f'{group}:{artifact}:{version}', _line_of(text, artifact)))
    artifact_id = root.findtext(f'{ns}artifactId') or root.findtext(f'.//{ns}artifactId')
    return ManifestInfo(
        path=path, ecosystem='Java', package_managers=['Maven'], frameworks=frameworks, dependencies=deps,
        raw_summary={'artifactId': artifact_id},
    )


def _parse_gradle(path: str, text: str) -> ManifestInfo:
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    for index, raw in enumerate(text.splitlines(), start=1):
        for match in re.finditer(r'["\']([\w.-]+:[\w.-]+)(?::([\w.-]+))?["\']', raw):
            coords, version = match.group(1), match.group(2) or ''
            deps.append(_dep(coords, version, 'gradle'))
            lower = coords.lower()
            for key, title in _JAVA_FRAMEWORKS.items():
                if key in lower:
                    frameworks.append(_framework_finding(title, path, raw.strip(), index))
        if 'org.springframework.boot' in raw or 'spring-boot' in raw:
            frameworks.append(_framework_finding('Spring Boot', path, raw.strip(), index))
    return ManifestInfo(path=path, ecosystem='Java', package_managers=['Gradle'], frameworks=frameworks, dependencies=deps)


def _parse_composer(path: str, text: str) -> ManifestInfo:
    data = json.loads(text)
    deps: list[dict[str, Any]] = []
    frameworks: list[Finding] = []
    for section in ('require', 'require-dev'):
        block = data.get(section) or {}
        if isinstance(block, dict):
            for name, version in block.items():
                deps.append(_dep(str(name), str(version), section))
                if str(name).lower() == 'laravel/framework':
                    frameworks.append(_framework_finding('Laravel', path, f'{name}: {version}', _line_of(text, str(name))))
                if str(name).lower().startswith('symfony/'):
                    frameworks.append(_framework_finding('Symfony', path, f'{name}: {version}', _line_of(text, str(name))))
    return ManifestInfo(
        path=path, ecosystem='PHP', package_managers=['Composer'], frameworks=frameworks, dependencies=deps,
        raw_summary={'name': data.get('name')},
    )


def summarize_stack(manifests: list[ManifestInfo], languages: dict[str, int]) -> dict[str, Any]:
    frameworks: list[dict[str, Any]] = []
    frameworks_other: list[dict[str, Any]] = []
    seen: set[str] = set()
    seen_other: set[str] = set()
    managers: list[str] = []
    ecosystems: list[str] = []
    for manifest in manifests:
        for manager in manifest.package_managers:
            if manager not in managers:
                managers.append(manager)
        if manifest.ecosystem not in ecosystems and manifest.ecosystem != 'unknown':
            ecosystems.append(manifest.ecosystem)
        for finding in manifest.frameworks:
            payload = finding.to_dict()
            if finding.evidence_scope == 'production':
                if finding.title not in seen:
                    seen.add(finding.title)
                    frameworks.append(payload)
            elif finding.title not in seen_other:
                seen_other.add(finding.title)
                frameworks_other.append(payload)
    return {
        'languages': languages,
        'ecosystems': ecosystems,
        'package_managers': managers,
        'frameworks': frameworks,
        'frameworks_non_production': frameworks_other,
        'manifest_paths': [item.path for item in manifests],
        'note': (
            'frameworks lists only dependencies declared in production-scoped manifests. '
            'References in tests, fixtures, documentation or tooling do not appear here.'
        ),
    }
