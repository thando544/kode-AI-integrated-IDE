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
             'START HERE. Returns the top-level layout, languages by file count, and the contents of README and manifest files '
             '(package.json, pyproject.toml, ...). Call this before anything else to understand the project.', _obj({})),
    ToolSpec('list_dir', 'List files and folders under a directory. Names, kinds and sizes only. Depth 1-3.',
             _obj({'path': {'type': 'string', 'description': 'Directory relative to the project root. Empty for the root.'},
                   'depth': {'type': 'integer', 'description': 'Levels to include, 1 to 3. Default 1.'}})),
    ToolSpec('search_code', 'Find an exact phrase (not a regex) in the project. Returns path, line number and the line.',
             _obj({'query': {'type': 'string', 'description': 'Exact text to find.'},
                   'path': {'type': 'string', 'description': 'Optional directory to limit the search.'}}, ['query'])),
    ToolSpec('read_file', 'Read a line range of one file. At most 200 lines per call; use start and end to page through a long file.',
             _obj({'path': {'type': 'string'}, 'start': {'type': 'integer', 'description': 'First line, from 1.'},
                   'end': {'type': 'integer', 'description': 'Last line.'}}, ['path'])),
    ToolSpec('edit_file',
             'Replace exact text in an existing file. old_text must match the file exactly once, including whitespace. '
             'Read the file first. The person approves each edit.',
             _obj({'path': {'type': 'string'}, 'old_text': {'type': 'string'}, 'new_text': {'type': 'string'}},
                  ['path', 'old_text', 'new_text']), needs_approval=True),
    ToolSpec('create_file', 'Create a new file. Fails if it already exists. The person approves each new file.',
             _obj({'path': {'type': 'string'}, 'content': {'type': 'string'}}, ['path', 'content']), needs_approval=True),
    ToolSpec('run_checks',
             "Run the project typecheck, or its tests. Only the project's own script runs (npm typecheck/check/test, or pytest). "
             'The person approves each run.',
             _obj({'check': {'type': 'string', 'enum': ['typecheck', 'test']}}, ['check']), needs_approval=True),
)
SPEC_BY_NAME = {spec.name: spec for spec in SPECS}
