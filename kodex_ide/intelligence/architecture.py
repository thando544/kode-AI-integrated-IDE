"""Architecture and execution-flow heuristics with verified/inferred/unknown labels."""
from __future__ import annotations

import re
from typing import Any

from .cache import ContentCache
from .scanner import ScanResult, files_of_kind
from .types import Evidence, Finding, Relationship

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


def analyse_architecture(scan: ScanResult, cache: ContentCache) -> dict[str, Any]:
    components: list[Finding] = []
    relationships: list[Relationship] = []
    routes: list[Finding] = []
    data_flow: list[Finding] = []

    sources = [item for item in files_of_kind(scan, 'source', 'test', 'migration') if item.skipped_reason is None]
    sources = sorted(sources, key=lambda item: item.path)[:MAX_FILES]

    for record in sources:
        cached = cache.get_text(record.path)
        if cached is None:
            continue
        routes.extend(_find_routes(record.path, cached.lines))
        components.extend(_find_named(record.path, cached.lines))
        for finding in _find_signals(record.path, cached.lines):
            components.append(finding)
            if finding.category in {'database', 'migration'}:
                data_flow.append(finding)
        relationships.extend(_route_to_handler_links(record.path, cached.lines))

    for record in files_of_kind(scan, 'migration'):
        components.append(Finding(
            title=f'migration file: {record.path}',
            detail='Classified as a database migration artifact by path.',
            status='verified',
            category='migration',
            evidence=[Evidence(path=record.path, status='verified', note='path classification')],
        ))

    return {
        'routes': [item.to_dict() for item in _dedupe(routes)][:80],
        'components': [item.to_dict() for item in _dedupe(components)][:120],
        'data_flow': [item.to_dict() for item in _dedupe(data_flow)][:60],
        'relationships': [item.to_dict() for item in relationships][:80],
        'limitations': [
            'Call graphs are partial: only patterns with textual evidence are reported.',
            'Relationships are never invented from filenames alone without a matching import or decorator.',
            'Dynamic routing and reflection-based frameworks may be under-reported (status: unknown).',
        ],
    }


def _find_routes(path: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    text = '\n'.join(lines)
    for pattern, note in _ROUTE_PATTERNS:
        for match in pattern.finditer(text):
            line_no = text.count('\n', 0, match.start()) + 1
            excerpt = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else match.group(0)
            route = match.group(match.lastindex) if match.lastindex else match.group(0)
            out.append(Finding(
                title=f'route {route}',
                detail=note,
                status='verified',
                category='route',
                evidence=[Evidence(path=path, start_line=line_no, end_line=line_no, excerpt=excerpt[:160], status='verified')],
            ))
    return out


def _find_named(path: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    for category, pattern, note in _NAMED_PATTERNS:
        for index, line in enumerate(lines, start=1):
            match = pattern.search(line)
            if not match:
                continue
            out.append(Finding(
                title=match.group(1),
                detail=note,
                status='verified',
                category=category,
                evidence=[Evidence(path=path, start_line=index, end_line=index, excerpt=line.strip()[:160], status='verified')],
            ))
    return out


def _find_signals(path: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    for category, pattern, note in _SIGNAL_PATTERNS:
        for index, line in enumerate(lines, start=1):
            match = pattern.search(line)
            if not match:
                continue
            out.append(Finding(
                title=f'{category}: {match.group(0)}',
                detail=note,
                status='verified',
                category=category,
                evidence=[Evidence(path=path, start_line=index, end_line=index, excerpt=line.strip()[:160], status='verified')],
            ))
    return out


def _route_to_handler_links(path: str, lines: list[str]) -> list[Relationship]:
    """Link a route decorator/call to the next def/function on following lines when present."""
    out: list[Relationship] = []
    def_patterns = [
        re.compile(r'^\s*(?:async\s+)?def\s+(\w+)\s*\('),
        re.compile(r'^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\('),
        re.compile(r'^\s*(?:public|protected|private)?\s*(?:static\s+)?[\w<>\[\]]+\s+(\w+)\s*\('),
    ]
    markers = ('.get(', '.post(', '.put(', '.delete(', '.patch(', '@app.', '@router.', 'Route::', 'RequestMapping', 'HandleFunc')
    for index, line in enumerate(lines):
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
                    evidence=[
                        Evidence(
                            path=path, start_line=index + 1, end_line=ahead + 1,
                            excerpt=f'{line.strip()} → {lines[ahead].strip()}'[:160],
                            status='verified',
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
        key = f'{item.category}|{item.title}|{evidence.path if evidence else ""}|{evidence.start_line if evidence else ""}'
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique
