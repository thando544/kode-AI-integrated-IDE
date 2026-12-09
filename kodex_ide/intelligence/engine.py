"""Repository Intelligence Engine — read-only orchestration over a Project."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..safety import Project
from .architecture import analyse_architecture
from .cache import ContentCache
from .conventions import analyze_conventions
from .deps import import_relationships, package_dependencies
from .entrypoints import discover_entrypoints, discover_startup_relationships
from .manifests import discover_manifests, summarize_stack
from .report import build_report, observation_from_parts, relationships_to_dicts, render_text_report
from .scanner import ScanResult, files_of_kind, scan_repository

# Process-local indexes keyed by real project root. Invalidated when fingerprints change.
_INDEXES: dict[str, 'RepositoryIndex'] = {}


@dataclass
class RepositoryIndex:
    root: str
    scan: ScanResult
    file_fingerprints: dict[str, str] = field(default_factory=dict)
    payload: dict[str, Any] | None = None

    def is_current(self, fresh: ScanResult) -> bool:
        # Truncated scans omit files beyond the limit, so fingerprint equality
        # cannot prove the unindexed region is unchanged. Never reuse them.
        if fresh.truncated or self.scan.truncated:
            return False
        if fresh.files_seen != self.scan.files_seen:
            return False
        fresh_map = {item.path: item.fingerprint for item in fresh.files}
        return fresh_map == self.file_fingerprints


class RepositoryIntelligence:
    """Build and query a structured understanding of one workspace. Never modifies it."""

    def __init__(self, project: Project):
        self.project = project
        self.cache = ContentCache(project)

    def analyze(self, *, force: bool = False) -> dict[str, Any]:
        """Return a full evidence-backed report dict. Uses incremental cache when valid."""
        key = str(self.project.root)
        scan = scan_repository(self.project)
        cached = _INDEXES.get(key)
        if not force and cached is not None and cached.payload is not None and cached.is_current(scan):
            report = dict(cached.payload)
            report['index_meta'] = {
                **(report.get('index_meta') or {}),
                'cache': 'hit',
                'reused': True,
            }
            return report

        self.cache.clear()
        payload = self._build_payload(scan)
        report = build_report(payload)
        _INDEXES[key] = RepositoryIndex(
            root=key,
            scan=scan,
            file_fingerprints={item.path: item.fingerprint for item in scan.files},
            payload=report,
        )
        return report

    def overview(self) -> dict[str, Any]:
        """Compact overview suitable for the existing project_overview tool."""
        report = self.analyze()
        overview = report.get('project_overview') or {}
        stack = report.get('technology_stack') or {}
        entrypoints = report.get('application_entry_points') or []
        module_map = report.get('module_map') or []
        module_paths = {
            item.get('path')
            for item in module_map
            if item.get('kind') == 'source' and item.get('evidence_scope') == 'production'
        }
        entrypoint_paths = {
            (item.get('evidence') or [{}])[0].get('path')
            for item in entrypoints
            if item.get('evidence_scope', 'production') == 'production'
        }
        import_counts: dict[str, int] = {}
        imported_by_module: dict[str, int] = {}
        for relation in (report.get('dependency_map') or {}).get('import_relationships') or []:
            if (
                relation.get('evidence_scope') == 'production'
                and relation.get('status') == 'verified'
            ):
                target = relation.get('target')
                if target in module_paths:
                    import_counts[target] = import_counts.get(target, 0) + 1
                    source = relation.get('source')
                    if source in module_paths:
                        imported_by_module[source] = imported_by_module.get(source, 0) + 1
        important_modules = [
            item for item in module_map
            if item.get('path') in module_paths
        ]
        important_modules.sort(key=lambda item: (
            -(
                (100 if item.get('path') in entrypoint_paths else 0)
                + min(import_counts.get(item.get('path'), 0), 20) * 3
                + min(imported_by_module.get(item.get('path'), 0), 10) * 3
            ),
            str(item.get('path') or '').count('/'),
            str(item.get('path') or ''),
        ))
        return {
            'project': overview.get('project') or self.project.name,
            'top_level': [
                item for item in (overview.get('top_level') or [])
                if item.get('kind') == 'dir'
            ],
            'languages_by_file_count': overview.get('languages_by_file_count') or {},
            'files_scanned': overview.get('files_seen') or overview.get('files_indexed') or 0,
            'files_indexed': overview.get('files_indexed') or 0,
            'kind_counts': overview.get('kind_counts') or {},
            'ecosystems': stack.get('ecosystems') or [],
            'package_managers': stack.get('package_managers') or [],
            'frameworks': [item.get('title') for item in stack.get('frameworks') or []],
            'entry_points': [
                {
                    'title': item.get('title'),
                    'status': item.get('status'),
                    'evidence_scope': item.get('evidence_scope'),
                    'path': (item.get('evidence') or [{}])[0].get('path'),
                    'line': (item.get('evidence') or [{}])[0].get('start_line'),
                }
                for item in entrypoints[:12]
                if item.get('evidence_scope', 'production') == 'production'
            ],
            'important_modules': [
                {
                    key: item.get(key)
                    for key in ('path', 'kind', 'language', 'status', 'evidence_scope')
                    if key in item
                }
                for item in important_modules[:24]
            ],
            'manifest_paths': stack.get('manifest_paths') or [],
            'conventions': report.get('conventions') or {},
            'testing': {
                'test_file_count': (report.get('testing_infrastructure') or {}).get('test_file_count', 0),
                'test_directories': (report.get('testing_infrastructure') or {}).get('test_directories') or [],
                'test_files_sample': (report.get('testing_infrastructure') or {}).get('test_files_sample', [])[:40],
            },
            'truncated': overview.get('truncated', False),
            'next_step': (
                'Call architecture_report for the full evidence-backed analysis and Mermaid diagram. '
                'Use read_file on entry points and important modules before editing.'
            ),
            'analysis_cache': (report.get('index_meta') or {}).get('cache', 'miss'),
        }

    def text_report(self, *, force: bool = False) -> str:
        return render_text_report(self.analyze(force=force))

    def _build_payload(self, scan: ScanResult) -> dict[str, Any]:
        manifests = discover_manifests(scan, self.cache)
        stack = summarize_stack(manifests, scan.languages)
        entrypoints = discover_entrypoints(scan, self.cache, manifests)
        startup = discover_startup_relationships(scan, self.cache, entrypoints)
        imports, import_meta = import_relationships(scan, self.cache)
        architecture = analyse_architecture(scan, self.cache)
        testing = self._testing(scan, manifests)
        modules = self._module_map(scan)
        conventions = analyze_conventions(
            scan,
            self.cache,
            architecture,
            relationships_to_dicts(imports),
        )
        observations = self._observations(
            scan, stack, entrypoints, architecture, testing, import_meta=import_meta,
        )

        # Top-level names from directories + files with no slash.
        names = sorted({
            *(item.split('/', 1)[0] + ('/' if '/' in item else '') for item in scan.directories if '/' not in item),
            *(item.path for item in scan.files if '/' not in item.path),
        })
        top_level = [{'path': name, 'kind': 'dir' if name.endswith('/') else 'file'} for name in names[:80]]

        limitations = [
            'Analysis is read-only and does not execute project code.',
            'Secret and blocked paths are excluded by safety.Project.resolve.',
            'Large or binary files are classified but not content-scanned.',
            'Findings are scoped (production/test/fixture/documentation/tooling); scopes are never upgraded.',
            'Architecture diagrams only draw edges from discovered relationships.',
        ]
        limitations.extend(_import_cap_limitations(import_meta))

        return {
            'project_overview': {
                'project': self.project.name,
                'root': str(self.project.root),
                'files_indexed': len(scan.files),
                'files_seen': scan.files_seen,
                'truncated': scan.truncated,
                'languages_by_file_count': scan.languages,
                'kind_counts': scan.kind_counts,
                'top_level': top_level,
                'skipped_dirs_sample': scan.skipped_dirs[:40],
            },
            'technology_stack': stack,
            'entrypoints': [item.to_dict() for item in entrypoints],
            'startup_relationships': relationships_to_dicts(startup),
            'module_map': modules,
            'dependency_map': {
                'packages': package_dependencies(manifests),
                'import_relationships': relationships_to_dicts(imports),
            },
            'architecture': architecture,
            'conventions': conventions,
            'testing': testing,
            'observations': observations,
            'limitations': limitations,
            'cache_stats': self.cache.stats(),
            'index_meta': {
                'cache': 'miss',
                'reused': False,
                'scan_limit_hit': scan.truncated,
            },
        }

    def _module_map(self, scan: ScanResult) -> list[dict[str, Any]]:
        important = []
        for record in scan.files:
            if record.kind in {'secret', 'binary', 'asset', 'generated'}:
                continue
            if record.kind in {'manifest', 'config', 'documentation', 'migration', 'build', 'deployment'}:
                important.append({
                    'path': record.path,
                    'kind': record.kind,
                    'language': record.language,
                    'status': 'verified',
                    'bytes': record.bytes,
                    'evidence_scope': record.scope,
                })
            elif record.kind == 'source' and record.path.count('/') <= 2:
                important.append({
                    'path': record.path,
                    'kind': record.kind,
                    'language': record.language,
                    'status': 'inferred',
                    'bytes': record.bytes,
                    'evidence_scope': record.scope,
                    'note': 'Top-level/near-root source module candidate',
                })
        return important[:120]

    def _testing(self, scan: ScanResult, manifests: list) -> dict[str, Any]:
        tests = files_of_kind(scan, 'test')
        directories = sorted({item.path.rsplit('/', 1)[0] for item in tests if '/' in item.path})
        findings = []
        for manifest in manifests:
            for script_name, command in manifest.scripts.items():
                if 'test' in script_name.lower() or 'pytest' in command.lower() or 'jest' in command.lower():
                    findings.append({
                        'title': f'test script:{script_name}',
                        'detail': command,
                        'status': 'verified',
                        'category': 'testing',
                        'evidence': [{'path': manifest.path, 'excerpt': f'{script_name}: {command}', 'status': 'verified'}],
                    })
            for dep in manifest.dependencies:
                name = str(dep.get('name', '')).lower()
                if name in {'pytest', 'jest', 'mocha', 'vitest', 'junit', 'phpunit', 'go test'} or name.endswith('junit-jupiter'):
                    findings.append({
                        'title': f'test dependency:{dep.get("name")}',
                        'detail': f'Declared in {manifest.path}',
                        'status': 'verified',
                        'category': 'testing',
                        'evidence': [{'path': manifest.path, 'excerpt': str(dep), 'status': 'verified'}],
                    })
        for item in scan.files:
            if item.path.endswith(('pytest.ini', 'phpunit.xml', 'phpunit.xml.dist', 'jest.config.js', 'vitest.config.ts')):
                findings.append({
                    'title': f'test config:{item.path}',
                    'detail': 'Test runner configuration file present.',
                    'status': 'verified',
                    'category': 'testing',
                    'evidence': [{'path': item.path, 'status': 'verified'}],
                })
        return {
            'test_file_count': len(tests),
            'test_directories': directories[:40],
            'test_files_sample': [item.path for item in tests[:40]],
            'findings': findings[:40],
        }

    def _observations(
        self,
        scan,
        stack,
        entrypoints,
        architecture,
        testing,
        *,
        import_meta: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        observations = []
        import_meta = import_meta or {}
        arch_caps = architecture.get('analysis_caps') or {}
        arch_capped = bool(arch_caps.get('file_cap_hit'))
        production_entries = [item for item in entrypoints if item.evidence_scope == 'production']
        if not production_entries:
            observations.append(observation_from_parts(
                'No verified production entry point',
                'No application entry point could be verified from production manifests or source patterns.',
                'unknown',
                evidence_scope='unknown',
                detection_method='observation',
            ))
        elif all(item.status != 'verified' for item in production_entries):
            observations.append(observation_from_parts(
                'Production entry points are inferred only',
                'Entry points were inferred from conventions; confirm before relying on them.',
                'inferred',
                production_entries,
                evidence_scope='production',
                detection_method='observation',
            ))
        if not stack.get('frameworks'):
            observations.append(observation_from_parts(
                'No production framework dependency verified',
                'No known web/app framework was found in production-scoped manifests.',
                'unknown',
                evidence_scope='unknown',
                detection_method='observation',
            ))
        if testing.get('test_file_count', 0) == 0:
            observations.append(observation_from_parts(
                'No test files classified',
                'No files matched test path/name heuristics.',
                'unknown',
                evidence_scope='test',
                detection_method='observation',
            ))
        if scan.truncated:
            observations.append(observation_from_parts(
                'Scan truncated',
                'File scan hit the configured limit; some files were not indexed.',
                'verified',
                evidence_scope='production',
                detection_method='observation',
            ))
        if arch_capped:
            observations.append(observation_from_parts(
                'Architecture analysis capped',
                (
                    f"Architecture analysis examined {arch_caps.get('examined_files')} of "
                    f"{arch_caps.get('eligible_files')} eligible files; remaining files were not "
                    f"content-scanned because the {arch_caps.get('file_limit')}-file limit was reached."
                ),
                'verified',
                evidence_scope='production',
                detection_method='observation',
            ))
        if import_meta.get('file_cap_hit'):
            observations.append(observation_from_parts(
                'Import analysis file cap reached',
                (
                    f"Import analysis examined {import_meta.get('examined_files')} of "
                    f"{import_meta.get('eligible_files')} eligible files; remaining files were not "
                    f"scanned for imports because the {import_meta.get('file_limit')}-file limit was reached."
                ),
                'verified',
                evidence_scope='production',
                detection_method='observation',
            ))
        if import_meta.get('relationship_cap_hit'):
            observations.append(observation_from_parts(
                'Import analysis relationship cap reached',
                (
                    f"Import analysis stopped after {import_meta.get('relationship_count')} relationships "
                    f"because the {import_meta.get('relationship_limit')}-relationship limit was reached; "
                    'additional import edges were omitted.'
                ),
                'verified',
                evidence_scope='production',
                detection_method='observation',
            ))
        routes = architecture.get('routes') or []
        non_prod_routes = architecture.get('routes_non_production') or []
        if routes:
            observations.append(observation_from_parts(
                'Production HTTP routes detected',
                f'{len(routes)} production route registration(s) found with textual evidence.',
                'verified',
                routes,
                evidence_scope='production',
                detection_method='observation',
            ))
            for route in routes[:20]:
                observations.append(route)
        else:
            if arch_capped:
                route_detail = (
                    'No production HTTP routes were verified among the examined files; '
                    'architecture analysis was capped.'
                )
            else:
                route_detail = 'No route registration patterns matched in production sources.'
            observations.append(observation_from_parts(
                'No production HTTP routes verified',
                route_detail,
                'unknown',
                evidence_scope='production',
                detection_method='observation',
            ))
        if non_prod_routes:
            observations.append(observation_from_parts(
                'Non-production HTTP routes retained separately',
                f'{len(non_prod_routes)} route(s) found in test/fixture/other scopes; not treated as app routes.',
                'verified',
                non_prod_routes[:8],
                evidence_scope='test',
                detection_method='observation',
            ))
        for component in (architecture.get('components') or [])[:30]:
            if component.get('evidence_scope') != 'production':
                continue
            if component.get('category') in {'controller', 'service', 'repository', 'worker', 'integration'}:
                observations.append(component)
        if not architecture.get('data_flow'):
            if arch_capped:
                data_detail = (
                    'No production database interactions were verified among the examined files; '
                    'architecture analysis was capped.'
                )
            else:
                data_detail = 'No ORM/SQL client usage matched known patterns in production sources.'
            observations.append(observation_from_parts(
                'No production database interactions verified',
                data_detail,
                'unknown',
                evidence_scope='production',
                detection_method='observation',
            ))
        return observations


def _import_cap_limitations(import_meta: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if import_meta.get('file_cap_hit'):
        lines.append(
            f"Import analysis examined {import_meta.get('examined_files')} of "
            f"{import_meta.get('eligible_files')} eligible files. Remaining files were not scanned "
            f"for imports because the {import_meta.get('file_limit')}-file analysis limit was reached."
        )
    if import_meta.get('relationship_cap_hit'):
        lines.append(
            f"Import analysis recorded {import_meta.get('relationship_count')} relationships and stopped "
            f"because the {import_meta.get('relationship_limit')}-relationship limit was reached; "
            'additional import edges were omitted.'
        )
    return lines


def invalidate_index(project: Project | None = None) -> None:
    if project is None:
        _INDEXES.clear()
        return
    _INDEXES.pop(str(project.root), None)


def analyze_project(project: Project, *, force: bool = False) -> dict[str, Any]:
    return RepositoryIntelligence(project).analyze(force=force)
