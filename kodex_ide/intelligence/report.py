"""Evidence-backed repository reports and Mermaid diagrams."""
from __future__ import annotations

import hashlib
from typing import Any

from .types import Finding, Relationship


def build_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Assemble the evidence-backed report sections from an engine payload."""
    stack = payload.get('technology_stack') or {}
    entrypoints = payload.get('entrypoints') or []
    modules = payload.get('module_map') or []
    deps = payload.get('dependency_map') or {}
    architecture = payload.get('architecture') or {}
    testing = payload.get('testing') or {}
    observations = payload.get('observations') or []
    limitations = list(payload.get('limitations') or [])
    limitations.extend(architecture.get('limitations') or [])

    production_entrypoints = [
        item for item in entrypoints if item.get('evidence_scope', 'production') == 'production'
    ]
    startup_links = payload.get('startup_relationships') or []
    import_links = [
        rel for rel in (deps.get('import_relationships') or [])
        if rel.get('evidence_scope', 'production') == 'production'
        and rel.get('status') == 'verified'
        and '/' in str(rel.get('target', ''))
    ]
    arch_links = [
        rel for rel in (architecture.get('relationships') or [])
        if rel.get('evidence_scope', 'production') == 'production'
        and rel.get('status') in {'verified', 'inferred'}
    ]

    mermaid = generate_mermaid(
        entrypoints=production_entrypoints,
        routes=architecture.get('routes') or [],
        components=[
            item for item in (architecture.get('components') or [])
            if item.get('evidence_scope', 'production') == 'production'
        ],
        relationships=startup_links + arch_links + import_links,
    )

    return {
        'project_overview': payload.get('project_overview') or {},
        'technology_stack': stack,
        'application_entry_points': production_entrypoints,
        'entry_points_non_production': [
            item for item in entrypoints if item.get('evidence_scope') != 'production'
        ],
        'module_map': modules,
        'dependency_map': deps,
        'data_flow_analysis': architecture.get('data_flow') or [],
        'data_flow_non_production': architecture.get('data_flow_non_production') or [],
        'routes_non_production': architecture.get('routes_non_production') or [],
        'startup_relationships': startup_links,
        'testing_infrastructure': testing,
        'conventions': payload.get('conventions') or {},
        'architectural_observations': observations,
        'known_limitations': _unique(limitations),
        'architecture_diagram_mermaid': mermaid,
        'cache_stats': payload.get('cache_stats') or {},
        'index_meta': payload.get('index_meta') or {},
    }


def generate_mermaid(
    *,
    entrypoints: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    components: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
) -> str:
    """Mermaid flowchart using only discovered relationship edges — never invented links."""
    nodes: dict[str, str] = {}
    edges: list[tuple[str, str, str]] = []

    def add_node(key: str, label: str) -> str:
        safe = _mermaid_id(key)
        # IDs are unique per original key; do not clobber a prior label on collision.
        nodes.setdefault(safe, _mermaid_label(label))
        return safe

    # Seed nodes from production entry points (no automatic edges).
    for item in entrypoints[:12]:
        if item.get('status') == 'unknown':
            continue
        if item.get('evidence_scope', 'production') != 'production':
            continue
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or item.get('title')
        add_node(f'entry:{path}', f'Entry: {item.get("title", path)}')

    # Production route/component nodes only — still no invented edges.
    for item in routes[:12]:
        if item.get('status') == 'unknown' or item.get('evidence_scope', 'production') != 'production':
            continue
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or 'route'
        add_node(f'route:{path}:{item.get("title")}', item.get('title', 'route'))

    for item in components:
        if item.get('category') not in {'controller', 'service', 'repository', 'database', 'worker'}:
            continue
        if item.get('status') == 'unknown' or item.get('evidence_scope', 'production') != 'production':
            continue
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or item.get('title')
        add_node(f'{item.get("category")}:{path}:{item.get("title")}', f'{item.get("category")}: {item.get("title")}')

    for rel in relationships:
        status = rel.get('status') or 'unknown'
        if status == 'unknown':
            continue
        if rel.get('evidence_scope', 'production') not in {'production', None, ''}:
            continue
        if status == 'inferred' and rel.get('kind') == 'imports' and '/' not in str(rel.get('target', '')):
            continue
        source = add_node(f'node:{rel.get("source")}', str(rel.get('source')))
        target = add_node(f'node:{rel.get("target")}', str(rel.get('target')))
        edges.append((source, target, status))

    if not nodes:
        return 'flowchart TD\n  unknown["Insufficient verified relationships for a diagram"]'

    lines = ['flowchart TD']
    for node_id, label in list(nodes.items())[:40]:
        lines.append(f'  {node_id}["{label}"]')
    seen_edges: set[tuple[str, str]] = set()
    for source, target, status in edges[:50]:
        if source not in nodes or target not in nodes or source == target:
            continue
        key = (source, target)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        arrow = '-->' if status == 'verified' else '-.->'
        lines.append(f'  {source} {arrow} {target}')
    if len(seen_edges) == 0:
        lines.append('  note["Nodes listed without invented edges; only discovered relationships are linked"]')
    return '\n'.join(lines)


def render_text_report(report: dict[str, Any]) -> str:
    """Human-readable report for CLI benchmarks."""
    lines: list[str] = []
    overview = report.get('project_overview') or {}
    lines.append(f"# Repository analysis: {overview.get('project', 'project')}")
    lines.append('')
    lines.append('## 1. Project overview')
    lines.append(f"- Files indexed: {overview.get('files_indexed')}")
    lines.append(f"- Truncated: {overview.get('truncated')}")
    lines.append(f"- Languages: {overview.get('languages_by_file_count')}")
    lines.append('')
    lines.append('## 2. Technology stack')
    stack = report.get('technology_stack') or {}
    lines.append(f"- Ecosystems: {', '.join(stack.get('ecosystems') or []) or 'unknown'}")
    lines.append(f"- Package managers: {', '.join(stack.get('package_managers') or []) or 'unknown'}")
    frameworks = [item.get('title') for item in stack.get('frameworks') or []]
    lines.append(f"- Frameworks (production manifests): {', '.join(frameworks) or 'none verified'}")
    for item in stack.get('frameworks') or []:
        lines.extend(_format_finding(item))
    if stack.get('frameworks_non_production'):
        lines.append('- Non-production framework mentions (not treated as app stack):')
        for item in stack.get('frameworks_non_production') or []:
            lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 3. Application entry points')
    for item in report.get('application_entry_points') or []:
        lines.extend(_format_finding(item))
    if not report.get('application_entry_points'):
        lines.append('- unknown: no production entry points verified')
    if report.get('startup_relationships'):
        lines.append('- Startup relationships:')
        for rel in report.get('startup_relationships') or []:
            lines.append(
                f"  - [{rel.get('status')}/{rel.get('evidence_scope')}] "
                f"{rel.get('source')} --{rel.get('kind')}--> {rel.get('target')}"
            )
    lines.append('')
    lines.append('## 4. Module map')
    for item in report.get('module_map') or []:
        scope = item.get('evidence_scope') or item.get('scope') or ''
        scope_bit = f', scope={scope}' if scope else ''
        lines.append(
            f"- [{item.get('status', 'inferred')}] {item.get('path')} "
            f"({item.get('kind')}, {item.get('language')}{scope_bit})"
        )
    lines.append('')
    lines.append('## 5. Dependency map')
    deps = report.get('dependency_map') or {}
    lines.append(f"- Package dependencies listed: {len(deps.get('packages') or [])}")
    lines.append(f"- Import relationships listed: {len(deps.get('import_relationships') or [])}")
    for rel in (deps.get('import_relationships') or [])[:20]:
        lines.append(
            f"- [{rel.get('status')}/{rel.get('evidence_scope', 'unknown')}] "
            f"{rel.get('source')} --{rel.get('kind')}--> {rel.get('target')}"
        )
    lines.append('')
    lines.append('## 6. Data-flow analysis')
    for item in report.get('data_flow_analysis') or []:
        lines.extend(_format_finding(item))
    if not report.get('data_flow_analysis'):
        lines.append('- unknown: no production database interactions verified')
    if report.get('data_flow_non_production'):
        lines.append('- Non-production data-flow mentions:')
        for item in (report.get('data_flow_non_production') or [])[:10]:
            lines.extend(_format_finding(item))
    if report.get('routes_non_production'):
        lines.append('- Non-production routes (test/fixture/etc.):')
        for item in (report.get('routes_non_production') or [])[:10]:
            lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 7. Testing infrastructure')
    testing = report.get('testing_infrastructure') or {}
    lines.append(f"- Test files: {testing.get('test_file_count', 0)}")
    lines.append(f"- Test directories: {', '.join(testing.get('test_directories') or []) or 'none'}")
    for item in testing.get('findings') or []:
        lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 8. Repository conventions')
    conventions = report.get('conventions') or {}
    for item in conventions.get('formatting_configs') or []:
        lines.append(f"- Verified formatting configuration: {item.get('path')}")
    for item in conventions.get('architectural_patterns') or []:
        examples = ', '.join(
            example.get('name') or example.get('path') or ''
            for example in item.get('examples') or []
        )
        lines.append(
            f"- [{item.get('status')}] {item.get('count')} {item.get('name')} pattern(s)"
            + (f": {examples}" if examples else '')
        )
    for item in conventions.get('language_profiles') or []:
        lines.append(
            f"- [{item.get('status')}] {item.get('language')} annotations: "
            f"{item.get('annotated_signatures')}/{item.get('sampled_signatures')} "
            f"sampled function signatures"
        )
    for item in conventions.get('test_patterns') or []:
        lines.append(
            f"- Verified test framework import {item.get('name')} in {item.get('files')} test file(s)"
        )
    lines.append('')
    lines.append('## 9. Architectural observations')
    for item in report.get('architectural_observations') or []:
        lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 10. Known limitations')
    for item in report.get('known_limitations') or []:
        lines.append(f"- {item}")
    lines.append('')
    lines.append('## Architecture diagram (Mermaid)')
    lines.append('```mermaid')
    lines.append(report.get('architecture_diagram_mermaid') or '')
    lines.append('```')
    return '\n'.join(lines)


def _format_finding(item: dict[str, Any]) -> list[str]:
    scope = item.get('evidence_scope') or ((item.get('evidence') or [{}])[0].get('scope'))
    scope_bit = f'/{scope}' if scope else ''
    method = item.get('detection_method')
    method_bit = f' via {method}' if method else ''
    lines = [f"- [{item.get('status', 'unknown')}{scope_bit}] {item.get('title')}: {item.get('detail')}{method_bit}"]
    for evidence in item.get('evidence') or []:
        location = evidence.get('path', '')
        if evidence.get('start_line'):
            end = evidence.get('end_line') or evidence.get('start_line')
            location += f":{evidence['start_line']}-{end}"
        excerpt = evidence.get('excerpt') or evidence.get('note') or ''
        ev_scope = evidence.get('scope')
        scope_note = f' [{ev_scope}]' if ev_scope else ''
        lines.append(f"  evidence{scope_note}: {location} — {excerpt}")
    return lines


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _mermaid_id(value: str) -> str:
    """Readable sanitised prefix plus a digest of the full original key.

    Truncation applies to the sanitised prefix only; the 10-character SHA-256
    hex digest is then appended so distinct keys cannot collide.
    """
    cleaned = ''.join(ch if ch.isalnum() else '_' for ch in value)
    if not cleaned or cleaned[0].isdigit():
        cleaned = 'n_' + cleaned
    digest = hashlib.sha256(value.encode('utf-8')).hexdigest()[:10]
    # '_' + 10 hex chars = 11; keep total ID length <= 48.
    prefix = cleaned[: 48 - 11]
    return f'{prefix}_{digest}'


def _mermaid_label(value: str) -> str:
    """Flatten newlines, truncate display text, then Mermaid-entity-encode.

    Mermaid flowchart labels use ``#name;`` / ``#decimal;`` entities (not HTML
    ``&...;``). ``#`` is encoded first so literal entity-like text such as
    ``#quot;`` cannot be interpreted as an entity.
    """
    text = value.replace('\n', ' ')[:64]
    # Neutralise '#' before emitting any entity codes that themselves contain '#'.
    text = text.replace('#', '#35;')
    replacements = (
        ('"', '#quot;'),
        ('&', '#amp;'),
        ('[', '#91;'),
        (']', '#93;'),
        ('{', '#123;'),
        ('}', '#125;'),
        ('<', '#lt;'),
        ('>', '#gt;'),
        ('\\', '#92;'),
    )
    for raw, encoded in replacements:
        text = text.replace(raw, encoded)
    return text


def observation_from_parts(
    title: str,
    detail: str,
    status: str,
    findings: list[Finding] | list[dict[str, Any]] | None = None,
    *,
    evidence_scope: str = 'unknown',
    detection_method: str = 'observation',
) -> dict[str, Any]:
    evidence = []
    for item in findings or []:
        if isinstance(item, Finding):
            evidence.extend(ev.to_dict() for ev in item.evidence)
        else:
            evidence.extend(item.get('evidence') or [])
    return {
        'title': title,
        'detail': detail,
        'status': status,
        'category': 'observation',
        'finding_type': 'observation',
        'evidence_scope': evidence_scope,
        'detection_method': detection_method,
        'evidence': evidence[:8],
    }


def relationships_to_dicts(items: list[Relationship]) -> list[dict[str, Any]]:
    return [item.to_dict() for item in items]
