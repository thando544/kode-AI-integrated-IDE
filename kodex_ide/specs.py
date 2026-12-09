"""Tool definitions the model sees. Side-effecting tools are marked needs_approval."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    needs_approval: bool = False

    def as_ollama(self) -> dict[str, Any]:
        return {'type': 'function', 'function': {'name': self.name, 'description': self.description, 'parameters': self.parameters}}


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {'type': 'object', 'properties': properties, 'required': required or []}


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec('project_overview',
             'START HERE. Read-only repository intelligence overview: languages, frameworks, package managers, '
             'entry-point candidates with evidence, prioritized source modules, test summary, coding-convention hints, '
             'and manifest excerpts. '
             'Call this before anything else to understand the project. Does not modify or execute the project.',
             _obj({})),
    ToolSpec('architecture_report',
             'Read-only evidence-backed architecture report for the opened project: stack, entry points, module map, '
             'dependencies, data-flow, testing, coding conventions, observations, limitations, and a Mermaid diagram. '
             'Every significant finding includes path, line range when known, evidence, and verified/inferred/unknown status. '
             'Does not modify or execute the project. Optional section: all, overview, stack, entrypoints, modules, '
             'dependencies, data_flow, testing, conventions, observations, limitations, mermaid.',
             _obj({'section': {'type': 'string', 'description': 'Report section to return. Default all.'},
                   'force': {'type': 'boolean', 'description': 'Rebuild the index even if fingerprints are unchanged.'}})),
    ToolSpec('list_dir', 'List files and folders under a directory. Names, kinds and sizes only. Depth 1-3.',
             _obj({'path': {'type': 'string', 'description': 'Directory relative to the project root. Empty for the root.'},
                   'depth': {'type': 'integer', 'description': 'Levels to include, 1 to 3. Default 1.'}})),
    ToolSpec('search_code', 'Find an exact phrase (not a regex) in the project. Returns path, line number and the line.',
             _obj({'query': {'type': 'string', 'description': 'Exact text to find.'},
                   'path': {'type': 'string', 'description': 'Optional directory to limit the search.'}}, ['query'])),
    ToolSpec('read_file', 'Read a line range of one file. At most 200 lines per call; use start and end to page through a long file.',
             _obj({'path': {'type': 'string'}, 'start': {'type': 'integer', 'description': 'First line, from 1.'},
                   'end': {'type': 'integer', 'description': 'Last line.'}}, ['path'])),
    ToolSpec('diagnose_file',
             'Run safe, non-executing diagnostics on one file (Python syntax/import resolution, JSON, TOML, or XML). '
             'Returns line-based findings. Does not run project scripts.',
             _obj({'path': {'type': 'string', 'description': 'File relative to the project root.'}}, ['path'])),
    ToolSpec('edit_file',
             'Replace exact text in an existing file. old_text must match the file exactly once, including whitespace. '
             'Read the file first. The person approves each edit.',
             _obj({'path': {'type': 'string'}, 'old_text': {'type': 'string'}, 'new_text': {'type': 'string'}},
                  ['path', 'old_text', 'new_text']), needs_approval=True),
    ToolSpec('create_file', 'Create a new file. Fails if it already exists. The person approves each new file.',
             _obj({'path': {'type': 'string'}, 'content': {'type': 'string'}}, ['path', 'content']), needs_approval=True),
    ToolSpec('run_checks',
             'Run a configured project type checker or test suite. Type checking supports npm typecheck/check scripts, '
             'TypeScript tsconfig, configured Python pyright/mypy/ruff, Go vet, and Rust cargo check; '
             'tests use npm test or the Python test runner. '
             'Project commands may execute code and require explicit approval each time.',
             _obj({'check': {'type': 'string', 'enum': ['typecheck', 'test']}}, ['check']), needs_approval=True),
)
SPEC_BY_NAME = {spec.name: spec for spec in SPECS}
