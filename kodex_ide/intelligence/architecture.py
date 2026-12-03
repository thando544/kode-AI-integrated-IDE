"""Architecture and execution-flow heuristics with scoped evidence labels."""
from __future__ import annotations

import re
from typing import Any

from .cache import ContentCache
from .classify import evidence_scope, is_meta_detection_line
from .scanner import ScanResult, files_of_kind
from .types import Evidence, EvidenceScope, Finding, Relationship

MAX_FILES = 160

_ROUTE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r'@(app|router|api)\.(get|post|put|patch|delete|route)\s*\(\s*[\'"]([^\'"]+)'), 'Python decorator route'),
    (re.compile(r'\b(app|router|api)\.(get|post|put|patch|delete)\s*\(\s*[\'"]([^\'"]+)'), 'Express-style route'),
    (re.compile(r'@(Get|Post|Put|Patch|Delete|RequestMapping|GetMapping|PostMapping)\s*\(\s*[\'"]?([^\'")\s]+)'), 'Java/Spring or NestJS route'),
    (re.compile(r'Route::(get|post|put|patch|delete)\s*\(\s*[\'"]([^\'"]+)'), 'Laravel route'),
    (re.compile(r'\.(Methods|HandleFunc|Handle)\s*\(\s*[\'"]([^\'"]+)'), 'Go HTTP route'),
]

_NAMED_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ('service', re.compile(r'class\s+(\w*Service)\b'), 'Service class'),
    ('controller', re.compile(r'class\s+(\w*Controller)\b'), 'Controller class'),
    ('repository', re.compile(r'class\s+(\w*(Repository|Repo|DAO))\b'), 'Data-access class'),
]

_SIGNAL_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ('database', re.compile(r'\b(sqlalchemy|SessionLocal|create_engine|prisma\.|mongoose\.|sequelize|django\.db|JdbcTemplate|EntityManager|psycopg|sqlite3|SQLModel)\b'), 'Database client/ORM usage'),
    ('migration', re.compile(r'\b(alembic|flyway|liquibase|knex\.migrate)\b'), 'Migration tooling reference'),
    ('worker', re.compile(r'\b(Celery|SharedTask|Bull\b|BackgroundTasks|APScheduler)\b'), 'Background/async worker signal'),
    ('integration', re.compile(r'\b(requests\.|httpx\.|axios\.|fetch\s*\(|OkHttp|RestTemplate|WebClient)\b'), 'HTTP client / external call'),
]

_CODE_LANGUAGES = frozenset({
    'Python', 'TypeScript', 'JavaScript', 'Java', 'Kotlin', 'C#', 'C', 'C++', 'Go', 'Rust',
    'Ruby', 'PHP', 'Swift', 'SQL', 'Shell',
})


def analyse_architecture(scan: ScanResult, cache: ContentCache) -> dict[str, Any]:
    components: list[Finding] = []
    relationships: list[Relationship] = []
    routes: list[Finding] = []
    data_flow: list[Finding] = []

    eligible = [
        item for item in files_of_kind(scan, 'source', 'test', 'migration')
        if item.skipped_reason is None
        and item.scope not in {'tooling', 'documentation', 'generated'}
        and (item.language in _CODE_LANGUAGES or item.kind == 'migration')
    ]
    eligible = sorted(eligible, key=lambda item: item.path)
    eligible_count = len(eligible)
    file_cap_hit = eligible_count > MAX_FILES
    sources = eligible[:MAX_FILES]
    examined_count = len(sources)

    for record in sources:
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        scope = record.scope
        routes.extend(_find_routes(record.path, cached.lines, scope))
        components.extend(_find_named(record.path, cached.lines, scope))
        for finding in _find_signals(record.path, cached.lines, scope):
            components.append(finding)
            if finding.category in {'database', 'migration'}:
                data_flow.append(finding)
        relationships.extend(_route_to_handler_links(record.path, cached.lines, scope))

    for record in files_of_kind(scan, 'migration'):
        if record.scope == 'tooling':
            continue
        components.append(Finding(
            title=f'migration file: {record.path}',
            detail='Classified as a database migration artifact by path.',
            status='verified',
            category='migration',
            finding_type='migration',
            evidence_scope=record.scope,
            detection_method='path_classification',
            evidence=[Evidence(
                path=record.path, status='verified', scope=record.scope,
                method='path_classification', note='path classification',
            )],
        ))

    production_routes = [item for item in routes if item.evidence_scope == 'production']
    non_production_routes = [item for item in routes if item.evidence_scope != 'production']

    limitations = [
        'Call graphs are partial: only patterns with textual evidence are reported.',
        'Relationships are never invented from filenames alone without a matching import or decorator.',
        'Detector pattern definitions inside tooling code are ignored as application evidence.',
        'Test/fixture/documentation/tooling matches are retained separately and never prove production behaviour.',
        'Dynamic routing and reflection-based frameworks may be under-reported (status: unknown).',
    ]
    if file_cap_hit:
        limitations.append(
            f'Architecture analysis examined {examined_count} of {eligible_count} eligible files. '
            f'Remaining files were not content-scanned because the {MAX_FILES}-file analysis limit was reached.'
        )

    return {
        'routes': [item.to_dict() for item in _dedupe(production_routes)][:80],
        'routes_non_production': [item.to_dict() for item in _dedupe(non_production_routes)][:80],
        'components': [item.to_dict() for item in _dedupe(components)][:120],
        'data_flow': [item.to_dict() for item in _dedupe([
            item for item in data_flow if item.evidence_scope == 'production'
        ])][:60],
        'data_flow_non_production': [item.to_dict() for item in _dedupe([
            item for item in data_flow if item.evidence_scope != 'production'
        ])][:60],
        'relationships': [item.to_dict() for item in relationships if item.evidence_scope == 'production'][:80],
        'limitations': limitations,
        'analysis_caps': {
            'eligible_files': eligible_count,
            'examined_files': examined_count,
            'file_cap_hit': file_cap_hit,
            'file_limit': MAX_FILES,
        },
    }


def _find_routes(path: str, lines: list[str], scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    text = '\n'.join(lines)
    for pattern, note in _ROUTE_PATTERNS:
        for match in pattern.finditer(text):
            line_no = text.count('\n', 0, match.start()) + 1
            if 0 < line_no <= len(lines) and is_meta_detection_line(lines[line_no - 1]):
                continue
            excerpt = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else match.group(0)
            route = match.group(match.lastindex) if match.lastindex else match.group(0)
            detail = note if scope == 'production' else f'{note} (evidence scope: {scope})'
            out.append(Finding(
                title=f'route {route}',
                detail=detail,
                status='verified',
                category='route',
                finding_type='route',
                evidence_scope=scope,
                detection_method='route_pattern',
                evidence=[Evidence(
                    path=path, start_line=line_no, end_line=line_no, excerpt=excerpt[:160],
                    status='verified', scope=scope, method='route_pattern',
                )],
            ))
    return out


def _find_named(path: str, lines: list[str], scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    for category, pattern, note in _NAMED_PATTERNS:
        for index, line in enumerate(lines, start=1):
            if is_meta_detection_line(line):
                continue
            match = pattern.search(line)
            if not match:
                continue
            out.append(Finding(
                title=match.group(1),
                detail=note if scope == 'production' else f'{note} (evidence scope: {scope})',
                status='verified',
                category=category,
                finding_type=category,
                evidence_scope=scope,
                detection_method='named_type_pattern',
                evidence=[Evidence(
                    path=path, start_line=index, end_line=index, excerpt=line.strip()[:160],
                    status='verified', scope=scope, method='named_type_pattern',
                )],
            ))
    return out


def _find_signals(path: str, lines: list[str], scope: EvidenceScope) -> list[Finding]:
    out: list[Finding] = []
    for category, pattern, note in _SIGNAL_PATTERNS:
        for index, line in enumerate(lines, start=1):
            if is_meta_detection_line(line):
                continue
            match = pattern.search(line)
            if not match:
                continue
            out.append(Finding(
                title=f'{category}: {match.group(0)}',
                detail=note if scope == 'production' else f'{note} (evidence scope: {scope})',
                status='verified',
                category=category,
                finding_type=category,
                evidence_scope=scope,
                detection_method='signal_pattern',
                evidence=[Evidence(
                    path=path, start_line=index, end_line=index, excerpt=line.strip()[:160],
                    status='verified', scope=scope, method='signal_pattern',
                )],
            ))
    return out


def _route_to_handler_links(path: str, lines: list[str], scope: EvidenceScope) -> list[Relationship]:
    """Link a route decorator/call to the next def/function on following lines when present."""
    out: list[Relationship] = []
    def_patterns = [
        re.compile(r'^\s*(?:async\s+)?def\s+(\w+)\s*\('),
        re.compile(r'^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\('),
        re.compile(r'^\s*(?:public|protected|private)?\s*(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\('),
    ]
    # Avoid bare ".get(" — that matches dict.get and creates false handler edges.
    markers = (
        '@app.', '@router.', '@api.', 'Route::', 'RequestMapping', 'GetMapping', 'PostMapping',
        'HandleFunc', 'app.get(', 'app.post(', 'app.put(', 'app.delete(', 'app.patch(',
        'router.get(', 'router.post(', 'router.put(', 'router.delete(', 'router.patch(',
        'api.get(', 'api.post(',
    )
    for index, line in enumerate(lines):
        if is_meta_detection_line(line):
            continue
        if not any(token in line for token in markers):
            continue
        for ahead in range(index + 1, min(index + 6, len(lines))):
            for pattern in def_patterns:
                match = pattern.search(lines[ahead])
                if not match:
                    continue
                handler = match.group(1)
                out.append(Relationship(
                    source=f'{path}:{index + 1}',
                    target=f'{path}:{handler}',
                    kind='route_handler',
                    status='verified',
                    evidence_scope=scope,
                    evidence=[
                        Evidence(
                            path=path, start_line=index + 1, end_line=ahead + 1,
                            excerpt=f'{line.strip()} → {lines[ahead].strip()}'[:160],
                            status='verified', scope=scope, method='route_handler_link',
                        ),
                    ],
                ))
                break
            else:
                continue
            break
    return out


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[str] = set()
    unique: list[Finding] = []
    for item in findings:
        evidence = item.evidence[0] if item.evidence else None
        key = (
            f'{item.category}|{item.title}|{item.evidence_scope}|'
            f'{evidence.path if evidence else ""}|{evidence.start_line if evidence else ""}'
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique
