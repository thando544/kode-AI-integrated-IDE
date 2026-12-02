"""Terminal front end. Useful for trying the engine and for scripting benchmarks.

    python3 -m kodex_ide.cli PROJECT_DIR "task" [--model qwen3:8b] [--yes]
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .agent import Agent, AgentEvent
from .ollama import DEFAULT_URL, ModelError, OllamaClient
from .safety import PathError, Project
from .sessions import SessionLog
from .tools import Toolbox


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='kodex_ide.cli')
    parser.add_argument('project')
    parser.add_argument('task', nargs='?', help='Task for the model. Omit for an interactive prompt.')
    parser.add_argument('--model', default='qwen3:8b')
    parser.add_argument('--url', default=DEFAULT_URL)
    parser.add_argument('--context', type=int, default=16384)
    parser.add_argument('--max-steps', type=int, default=16)
    parser.add_argument('--yes', action='store_true', help='Approve edits, new files and checks without asking.')
    options = parser.parse_args(argv)
    try:
        project = Project(options.project)
    except PathError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2
    client = OllamaClient(options.url)
    try:
        available = client.models()
    except ModelError as error:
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
    agent = Agent(client, options.model, Toolbox(project), approve, listener, options.max_steps, options.context, log)
    print(f'Project: {project.root}\nModel: {options.model}\nSession log: {log.path}')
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


if __name__ == '__main__':
    raise SystemExit(main())
