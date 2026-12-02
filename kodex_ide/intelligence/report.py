"""Evidence-backed repository reports and Mermaid diagrams."""
from __future__ import annotations

from typing import Any

from .types import Finding, Relationship


def build_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Assemble the nine required sections from an engine payload."""
    stack = payload.get('technology_stack') or {}
    entrypoints = payload.get('entrypoints') or []
    modules = payload.get('module_map') or []
    deps = payload.get('dependency_map') or {}
    architecture = payload.get('architecture') or {}
    testing = payload.get('testing') or {}
    observations = payload.get('observations') or []
    limitations = list(payload.get('limitations') or [])
    limitations.extend(architecture.get('limitations') or [])

    mermaid = generate_mermaid(
        entrypoints=entrypoints,
        routes=architecture.get('routes') or [],
        components=architecture.get('components') or [],
        relationships=(architecture.get('relationships') or []) + (deps.get('import_relationships') or []),
    )

    return {
        'project_overview': payload.get('project_overview') or {},
        'technology_stack': stack,
        'application_entry_points': entrypoints,
        'module_map': modules,
        'dependency_map': deps,
        'data_flow_analysis': architecture.get('data_flow') or [],
        'testing_infrastructure': testing,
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
    """Produce a Mermaid flowchart only from sufficiently established nodes/edges."""
    nodes: dict[str, str] = {}
    edges: list[tuple[str, str, str]] = []

    def add_node(key: str, label: str) -> str:
        safe = _mermaid_id(key)
        nodes[safe] = _mermaid_label(label)
        return safe

    for item in entrypoints[:8]:
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or item.get('title')
        status = item.get('status') or 'unknown'
        if status == 'unknown':
            continue
        add_node(f'entry:{path}', f'Entry: {item.get("title", path)}')

    for item in routes[:12]:
        if item.get('status') == 'unknown':
            continue
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or 'route'
        add_node(f'route:{path}:{item.get("title")}', item.get('title', 'route'))
        # Connect first entry node to routes when both verified/inferred.
        if nodes:
            entry_id = next(iter(nodes))
            route_id = _mermaid_id(f'route:{path}:{item.get("title")}')
            if entry_id != route_id:
                edges.append((entry_id, route_id, item.get('status', 'inferred')))

    for item in components:
        if item.get('category') not in {'controller', 'service', 'repository', 'database', 'worker'}:
            continue
        if item.get('status') == 'unknown':
            continue
        evidence = (item.get('evidence') or [{}])[0]
        path = evidence.get('path') or item.get('title')
        add_node(f'{item.get("category")}:{path}:{item.get("title")}', f'{item.get("category")}: {item.get("title")}')

    for rel in relationships:
        status = rel.get('status') or 'unknown'
        if status == 'unknown':
            continue
        if status == 'inferred' and rel.get('kind') == 'imports' and '/' not in str(rel.get('target', '')):
            # Skip noisy third-party import edges in the diagram.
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
        lines.append('  note["Nodes found; relationships remain incomplete"]')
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
    lines.append(f"- Frameworks: {', '.join(frameworks) or 'none verified'}")
    for item in stack.get('frameworks') or []:
        lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 3. Application entry points')
    for item in report.get('application_entry_points') or []:
        lines.extend(_format_finding(item))
    if not report.get('application_entry_points'):
        lines.append('- unknown: no entry points verified')
    lines.append('')
    lines.append('## 4. Module map')
    for item in report.get('module_map') or []:
        lines.append(f"- [{item.get('status', 'inferred')}] {item.get('path')} ({item.get('kind')}, {item.get('language')})")
    lines.append('')
    lines.append('## 5. Dependency map')
    deps = report.get('dependency_map') or {}
    lines.append(f"- Package dependencies listed: {len(deps.get('packages') or [])}")
    lines.append(f"- Import relationships listed: {len(deps.get('import_relationships') or [])}")
    for rel in (deps.get('import_relationships') or [])[:20]:
        lines.append(
            f"- [{rel.get('status')}] {rel.get('source')} --{rel.get('kind')}--> {rel.get('target')}"
        )
    lines.append('')
    lines.append('## 6. Data-flow analysis')
    for item in report.get('data_flow_analysis') or []:
        lines.extend(_format_finding(item))
    if not report.get('data_flow_analysis'):
        lines.append('- unknown: no database interactions verified')
    lines.append('')
    lines.append('## 7. Testing infrastructure')
    testing = report.get('testing_infrastructure') or {}
    lines.append(f"- Test files: {testing.get('test_file_count', 0)}")
    lines.append(f"- Test directories: {', '.join(testing.get('test_directories') or []) or 'none'}")
    for item in testing.get('findings') or []:
        lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 8. Architectural observations')
    for item in report.get('architectural_observations') or []:
        lines.extend(_format_finding(item))
    lines.append('')
    lines.append('## 9. Known limitations')
    for item in report.get('known_limitations') or []:
        lines.append(f"- {item}")
    lines.append('')
    lines.append('## Architecture diagram (Mermaid)')
    lines.append('```mermaid')
    lines.append(report.get('architecture_diagram_mermaid') or '')
    lines.append('```')
    return '\n'.join(lines)


def _format_finding(item: dict[str, Any]) -> list[str]:
    lines = [f"- [{item.get('status', 'unknown')}] {item.get('title')}: {item.get('detail')}"]
    for evidence in item.get('evidence') or []:
        location = evidence.get('path', '')
        if evidence.get('start_line'):
            end = evidence.get('end_line') or evidence.get('start_line')
            location += f":{evidence['start_line']}-{end}"
        excerpt = evidence.get('excerpt') or evidence.get('note') or ''
        lines.append(f"  evidence: {location} — {excerpt}")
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
    cleaned = ''.join(ch if ch.isalnum() else '_' for ch in value)
    if not cleaned or cleaned[0].isdigit():
        cleaned = 'n_' + cleaned
    return cleaned[:48]


def _mermaid_label(value: str) -> str:
    return value.replace('"', "'").replace('\n', ' ')[:64]


def observation_from_parts(
    title: str,
    detail: str,
    status: str,
    findings: list[Finding] | list[dict[str, Any]] | None = None,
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
        'evidence': evidence[:8],
    }


def relationships_to_dicts(items: list[Relationship]) -> list[dict[str, Any]]:
    return [item.to_dict() for item in items]
