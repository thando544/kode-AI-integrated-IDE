"""Deterministic, read-only discovery of project commands."""
from __future__ import annotations

import json
import re
import shlex
import threading
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .intelligence.cache import ContentCache
from .intelligence.manifests import discover_manifests
from .intelligence.scanner import scan_repository
from .safety import Project

MAX_COMMANDS = 100
MAX_FILE_BYTES = 256_000

_ENV_ASSIGNMENT = re.compile(
    r"(?<![\w-])([A-Za-z_][A-Za-z0-9_]*)=(?:\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
)
_URL_CREDENTIALS = re.compile(r"(https?://)[^/@\s]+:[^/@\s]+@", re.IGNORECASE)
_SECRET_OPTION = re.compile(
    r"(?i)(--?(?:password|passwd|token|secret|api[-_]?key|client[-_]?secret)\s+)([^\s]+)"
)


def redact_command_text(value: str) -> str:
    """Remove inline environment assignments and common credential literals."""
    value = _ENV_ASSIGNMENT.sub(lambda match: f'{match.group(1)}=<redacted>', value)
    value = _URL_CREDENTIALS.sub(r'\1<redacted>@', value)
    return _SECRET_OPTION.sub(r'\1<redacted>', value)


@dataclass(frozen=True)
class ProjectCommand:
    command: str
    source: str
    detail: str = ''
    category: str = 'project'


@dataclass(frozen=True)
class CommandInventory:
    commands: tuple[ProjectCommand, ...]
    compose_services: tuple[str, ...]
    project_name: str
    languages: tuple[str, ...] = ()
    frameworks: tuple[str, ...] = ()
    package_managers: tuple[str, ...] = ()


class CommandDiscovery:
    """Cached command inventory built from bounded project metadata only."""

    def __init__(self, project: Project, *, ttl: float = 30.0, clock=time.monotonic):
        self.project = project
        self.ttl = ttl
        self.clock = clock
        self._lock = threading.Lock()
        self._cached_at = 0.0
        self._cached: CommandInventory | None = None

    def discover(self, *, force: bool = False) -> CommandInventory:
        with self._lock:
            if not force and self._cached is not None and self.clock() - self._cached_at < self.ttl:
                return self._cached
            inventory = self._build()
            self._cached = inventory
            self._cached_at = self.clock()
            return inventory

    def _build(self) -> CommandInventory:
        scan = scan_repository(self.project)
        cache = ContentCache(self.project)
        manifests = discover_manifests(scan, cache)
        commands: list[ProjectCommand] = []
        compose_services: list[str] = []
        known_paths = {record.path for record in scan.files}
        package_managers: dict[str, str] = {}
        for path in sorted(known_paths):
            parent = path.rsplit('/', 1)[0] if '/' in path else ''
            name = path.rsplit('/', 1)[-1]
            if name == 'pnpm-lock.yaml':
                package_managers[parent] = 'pnpm'
            elif name == 'yarn.lock':
                package_managers.setdefault(parent, 'yarn')
            elif name.startswith('bun.lock'):
                package_managers.setdefault(parent, 'bun')

        for manifest in manifests:
            if manifest.ecosystem == 'Node.js':
                parent = manifest.path.rsplit('/', 1)[0] if '/' in manifest.path else ''
                manager = package_managers.get(parent, 'npm')
                for name, detail in manifest.scripts.items():
                    if parent:
                        prefix = {'npm': 'npm --prefix', 'pnpm': 'pnpm --dir',
                                  'yarn': 'yarn --cwd', 'bun': 'bun --cwd'}[manager]
                        runner = f'{prefix} {shlex.quote(parent)} run'
                    else:
                        runner = f'{manager} run'
                    commands.append(ProjectCommand(
                        f'{runner} {shlex.quote(name)}', f'{manifest.path}#scripts.{name}',
                        redact_command_text(detail), 'script',
                    ))
            elif manifest.ecosystem == 'Python':
                for name, detail in manifest.scripts.items():
                    commands.append(ProjectCommand(
                        shlex.quote(name), f'{manifest.path}#scripts.{name}',
                        redact_command_text(detail), 'script',
                    ))
                if manifest.path.rsplit('/', 1)[-1].startswith('requirements'):
                    commands.append(ProjectCommand(
                        f'python -m pip install -r {shlex.quote(manifest.path)}', manifest.path, category='install'
                    ))
            elif manifest.ecosystem == 'Rust' and manifest.path.rsplit('/', 1)[-1] == 'Cargo.toml':
                commands.extend([
                    ProjectCommand(f'cargo test --manifest-path {shlex.quote(manifest.path)}', manifest.path, category='test'),
                    ProjectCommand(f'cargo build --manifest-path {shlex.quote(manifest.path)}', manifest.path, category='build'),
                    ProjectCommand(f'cargo run --manifest-path {shlex.quote(manifest.path)}', manifest.path, category='run'),
                ])
            elif manifest.ecosystem == 'Go' and manifest.path.rsplit('/', 1)[-1] == 'go.mod':
                parent = manifest.path.rsplit('/', 1)[0] if '/' in manifest.path else '.'
                commands.append(ProjectCommand(f'go test {shlex.quote(parent + "/...")}', manifest.path, category='test'))

        for path in sorted(known_paths):
            name = path.rsplit('/', 1)[-1]
            if name == 'Makefile' or name == 'makefile' or name == 'GNUmakefile':
                commands.extend(self._make_targets(path, cache))
            if name in {'compose.yaml', 'compose.yml', 'docker-compose.yaml', 'docker-compose.yml'}:
                services = self._compose_services(path, cache)
                compose_services.extend(services)
                commands.extend(self._compose_commands(path, services))
            if name == 'Dockerfile' or name.endswith('.Dockerfile'):
                commands.append(ProjectCommand(
                    f'docker build -f {shlex.quote(path)} .', path, 'Build the image from this Dockerfile.', 'docker'
                ))
            if name.startswith('README') or name.startswith('readme'):
                commands.extend(self._readme_commands(path, cache))

        unique: dict[str, ProjectCommand] = {}
        for item in commands:
            command = _single_line(redact_command_text(item.command))
            if not command:
                continue
            unique.setdefault(command, ProjectCommand(
                command, item.source, redact_command_text(item.detail), item.category
            ))
            if len(unique) >= MAX_COMMANDS:
                break

        try:
            from .intelligence import RepositoryIntelligence
            overview = RepositoryIntelligence(self.project).overview()
            languages = tuple((overview.get('languages_by_file_count') or {}).keys())[:12]
            frameworks = tuple(overview.get('frameworks') or [])[:20]
            managers = tuple(overview.get('package_managers') or [])[:12]
        except Exception:
            languages, frameworks, managers = (), (), ()

        return CommandInventory(
            tuple(unique.values()), tuple(dict.fromkeys(compose_services[:40])), self.project.name,
            languages, frameworks, managers,
        )

    def _read(self, path: str, cache: ContentCache) -> str:
        item = cache.get_text(path)
        if item is None or len(item.text.encode('utf-8', errors='replace')) > MAX_FILE_BYTES:
            return ''
        return item.text

    def _make_targets(self, path: str, cache: ContentCache) -> list[ProjectCommand]:
        out = []
        for line in self._read(path, cache).splitlines():
            match = re.match(r'^([A-Za-z0-9][A-Za-z0-9_./%-]*(?:\s+[A-Za-z0-9_./%-]+)*)\s*:(?![=])', line)
            if not match or line[:1].isspace():
                continue
            for target in match.group(1).split():
                if '%' not in target and not target.startswith('.'):
                    out.append(ProjectCommand(f'make {shlex.quote(target)}', path, category='make'))
        return out

    def _compose_services(self, path: str, cache: ContentCache) -> list[str]:
        text = self._read(path, cache)
        if path.endswith('.json'):
            try:
                data = json.loads(text)
                services = data.get('services') or {}
                return [str(name) for name in services][:40] if isinstance(services, dict) else []
            except (ValueError, TypeError):
                return []
        names: list[str] = []
        in_services = False
        service_indent = 0
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            indent = len(line) - len(line.lstrip(' '))
            body = line.strip()
            if not in_services and re.fullmatch(r'services\s*:\s*(?:#.*)?', body):
                in_services, service_indent = True, indent
                continue
            if not in_services:
                continue
            if indent <= service_indent:
                break
            if indent == service_indent + 2:
                match = re.match(r'^([A-Za-z0-9_.-]+)\s*:\s*(?:#.*)?$', body)
                if match:
                    names.append(match.group(1))
        return names[:40]

    @staticmethod
    def _compose_commands(path: str, services: list[str]) -> list[ProjectCommand]:
        file_opt = f'-f {shlex.quote(path)} '
        out = [
            ProjectCommand(f'docker compose {file_opt}up --build', path, 'Build and start Compose services.', 'docker'),
            ProjectCommand(f'docker compose {file_opt}ps', path, 'Show Compose service status.', 'docker'),
        ]
        for service in services[:8]:
            out.append(ProjectCommand(
                f'docker compose {file_opt}logs -f {shlex.quote(service)}', path,
                f'Follow logs for the {service} service.', 'docker',
            ))
        return out

    def _readme_commands(self, path: str, cache: ContentCache) -> list[ProjectCommand]:
        allowed = ('npm ', 'pnpm ', 'yarn ', 'bun ', 'make ', 'pytest', 'python ', 'python3 ',
                   'uv ', 'poetry ', 'pip ', 'docker ', 'docker-compose ', 'cargo ', 'go ',
                   'npx ', 'cmake ', 'ctest ', './', 'bash ', 'sh ')
        out: list[ProjectCommand] = []
        for line in self._read(path, cache).splitlines():
            command = line.strip()
            command = re.sub(r'^\$\s*', '', command)
            if command.startswith(allowed) and _single_line(command):
                out.append(ProjectCommand(command, path, category='documentation'))
        return out


def _single_line(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 500 or any(ord(char) < 32 for char in value):
        return ''
    return value
