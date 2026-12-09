"""The tools the model can call against one opened project."""
from __future__ import annotations

from typing import Any, Callable

from . import readers, writers
from .common import ToolError
from .safety import PathError, Project
from .specs import SPEC_BY_NAME, SPECS

__all__ = ['Toolbox', 'ToolError']

Handler = Callable[[Project, dict[str, Any]], dict[str, Any]]
HANDLERS: dict[str, Handler] = {
    'project_overview': readers.project_overview,
    'architecture_report': readers.architecture_report,
    'list_dir': readers.list_dir,
    'search_code': readers.search_code,
    'read_file': readers.read_file,
    'diagnose_file': readers.diagnose_file,
    'edit_file': writers.edit_file,
    'create_file': writers.create_file,
    'run_checks': writers.run_checks,
}


class Toolbox:
    def __init__(self, project: Project):
        self.project = project

    def specs(self) -> list[dict[str, Any]]:
        return [spec.as_ollama() for spec in SPECS]

    def needs_approval(self, name: str) -> bool:
        spec = SPEC_BY_NAME.get(name)
        return bool(spec and spec.needs_approval)

    def preview(self, name: str, args: dict[str, Any]) -> str:
        return writers.preview(self.project, name, args)

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = HANDLERS.get(name)
        if handler is None:
            return {'error': f'Unknown tool {name}. Use one of: {", ".join(HANDLERS)}.'}
        if not isinstance(args, dict):
            return {'error': 'Arguments must be an object.'}
        try:
            return handler(self.project, args)
        except (PathError, ToolError) as error:
            return {'error': str(error)}
