"""Plain-English descriptions of tool calls, shown as tidy activity rows in the chat."""
from __future__ import annotations

from typing import Any

# (icon name, past/present phrase builder)
ICONS = {
    'project_overview': 'view-list-symbolic', 'architecture_report': 'view-continuous-symbolic',
    'list_dir': 'folder-symbolic', 'search_code': 'system-search-symbolic',
    'read_file': 'text-x-generic-symbolic', 'edit_file': 'document-edit-symbolic', 'create_file': 'document-new-symbolic',
    'run_checks': 'media-playback-start-symbolic',
}


def describe_call(name: str, args: dict[str, Any]) -> str:
    path = str(args.get('path') or '').strip()
    if name == 'project_overview':
        return 'Looking at the project layout'
    if name == 'architecture_report':
        section = str(args.get('section') or 'all')
        return 'Analysing repository architecture' if section in ('', 'all') else f'Analysing architecture ({section})'
    if name == 'list_dir':
        return f'Browsing {path}' if path and path != '.' else 'Browsing the project root'
    if name == 'search_code':
        query = str(args.get('query') or '')
        return f'Searching for “{query[:50]}”'
    if name == 'read_file':
        start, end = args.get('start'), args.get('end')
        if start and end:
            return f'Reading {path}, lines {start}–{end}'
        return f'Reading {path}'
    if name == 'edit_file':
        return f'Editing {path}'
    if name == 'create_file':
        return f'Creating {path}'
    if name == 'run_checks':
        return f'Running the project {args.get("check", "check")}'
    return name.replace('_', ' ').capitalize()


def describe_result(name: str, result: dict[str, Any]) -> tuple[str, bool]:
    """A short outcome and whether it was a problem."""
    if 'error' in result:
        return str(result['error']), True
    if 'declined' in result:
        return 'Declined', True
    if name == 'search_code':
        count = len(result.get('matches', []))
        return f'{count} match{"" if count == 1 else "es"}', False
    if name == 'list_dir':
        count = len(result.get('entries', []))
        return f'{count} item{"" if count == 1 else "s"}', False
    if name == 'read_file':
        return f'{result.get("total_lines", 0)} lines in file', False
    if name == 'project_overview':
        languages = ', '.join(list(result.get('languages_by_file_count', {}))[:3])
        return languages or 'done', False
    if name == 'architecture_report':
        if 'section' in result and result.get('section') != 'project_overview':
            return result.get('section', 'section'), False
        entrypoints = result.get('application_entry_points') or []
        return f'{len(entrypoints)} entry point(s)', False
    if name == 'edit_file':
        return 'Saved', False
    if name == 'create_file':
        return 'Created', False
    if name == 'run_checks':
        status = str(result.get('status', ''))
        return status.replace('_', ' '), status not in ('passed', 'not_configured')
    return 'done', False
