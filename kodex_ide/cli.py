"""Terminal front end. Useful for trying the engine and for scripting benchmarks.

    python3 -m kodex_ide.cli PROJECT_DIR "task" [--model qwen3:8b] [--yes]
    python3 -m kodex_ide.cli PROJECT_DIR --analyze [--format json|text] [--out FILE] [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .agent import Agent, AgentEvent
from .intelligence import RepositoryIntelligence, invalidate_index
from .providers import ProviderConfig, ProviderError, create_provider
from .providers.config import SUPPORTED_PROVIDERS
from .providers.ollama import DEFAULT_OLLAMA_URL, PROVIDER_ID
from .safety import PathError, Project
from .sessions import SessionLog
from .tools import Toolbox


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='kodex_ide.cli')
    parser.add_argument('project')
    parser.add_argument('task', nargs='?', help='Task for the model. Omit for an interactive prompt.')
    parser.add_argument('--model', default='qwen3:8b')
    parser.add_argument(
        '--provider',
        default=PROVIDER_ID,
        help=f'Model provider id ({", ".join(sorted(SUPPORTED_PROVIDERS))}).',
    )
    parser.add_argument(
        '--url',
        default=DEFAULT_OLLAMA_URL,
        help='Provider base URL (Ollama default 127.0.0.1:11434; KODEX default 127.0.0.1:9931/v1).',
    )
    parser.add_argument('--context', type=int, default=16384)
    parser.add_argument('--max-steps', type=int, default=16)
    parser.add_argument('--yes', action='store_true', help='Approve edits, new files and checks without asking.')
    parser.add_argument('--analyze', action='store_true',
                        help='Run read-only repository intelligence and print a report (no model, no writes).')
    parser.add_argument('--format', choices=('text', 'json'), default='text',
                        help='Report format for --analyze (default: text).')
    parser.add_argument('--out', help='Write --analyze output to this file instead of stdout.')
    parser.add_argument('--force', action='store_true', help='Rebuild the intelligence index for --analyze.')
    options = parser.parse_args(argv)
    try:
        project = Project(options.project)
    except PathError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2

    if options.analyze:
        return _run_analyze(project, options.format, options.out, options.force)

    try:
        config = ProviderConfig(provider=options.provider, base_url=options.url, model=options.model)
        provider = create_provider(config)
    except ValueError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2
    try:
        available = provider.models()
    except ProviderError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2
    if options.model not in available:
        print(f'Error: model {options.model} is not installed. Installed: {", ".join(available) or "none"}', file=sys.stderr)
        return 2

    def listener(event: AgentEvent) -> None:
        if event.kind == 'assistant':
            print(f'\n{event.text}')
        elif event.kind == 'tool_call':
            print(f'  -> {event.text} {json.dumps(event.data.get("args", {}))[:160]}')
        elif event.kind == 'tool_result':
            result: dict[str, Any] = event.data['result']
            print(f'     {"error: " + result["error"] if "error" in result else "ok"}')
        elif event.kind == 'nudge':
            print('  (model announced an action without calling a tool; asking it to act)')
        elif event.kind in ('error', 'done'):
            print(f'[{event.kind}] {event.text}')

    def approve(name: str, _args: dict[str, Any], preview: str) -> bool:
        print(f'\n--- {name} needs approval ---\n{preview}\n')
        if options.yes:
            return True
        return input('Approve? [y/N] ').strip().lower() == 'y'

    log = SessionLog(project=project.name)
    agent = Agent(provider, options.model, Toolbox(project), approve, listener, options.max_steps, options.context, log)
    print(f'Project: {project.root}\nProvider: {provider.identity.id}\nModel: {options.model}\nSession log: {log.path}')
    if options.task:
        agent.run(options.task)
        return 0
    try:
        while True:
            task = input('\nTask (empty to quit): ').strip()
            if not task:
                return 0
            agent.run(task)
    except (EOFError, KeyboardInterrupt):
        return 0


def _run_analyze(project: Project, fmt: str, out: str | None, force: bool) -> int:
    if force:
        invalidate_index(project)
    engine = RepositoryIntelligence(project)
    report = engine.analyze(force=force)
    if fmt == 'json':
        body = json.dumps(report, indent=2, sort_keys=True)
    else:
        body = engine.text_report(force=False)
    if out:
        path = Path(out).expanduser()
        path.write_text(body + ('' if body.endswith('\n') else '\n'), encoding='utf-8')
        print(f'Wrote {fmt} report to {path}', file=sys.stderr)
    else:
        print(body)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
