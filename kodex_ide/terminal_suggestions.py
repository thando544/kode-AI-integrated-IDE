"""Contextual, non-executing command suggestions for the VTE terminal."""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .command_discovery import CommandDiscovery, ProjectCommand, redact_command_text
from .providers.base import ProviderError
from .safety import Project
from .terminal_safety import CommandRisk, classify_command

MIN_QUERY = 4
MAX_SUGGESTIONS = 5
MAX_RECENT = 5


@dataclass(frozen=True)
class TerminalSuggestion:
    command: str
    explanation: str
    source: str
    risk: CommandRisk


@dataclass(frozen=True)
class SuggestionResponse:
    local: tuple[TerminalSuggestion, ...]
    contextual: tuple[TerminalSuggestion, ...]
    error: str = ''
    pending: bool = False


class TerminalSuggestionService:
    """Local discovery plus a bounded, no-tools provider request."""

    def __init__(self, project: Project, provider, model: str, *, clock=time.monotonic,
                 cache_ttl: float = 120, rate_interval: float = 2):
        self.project, self.provider, self.model = project, provider, model
        self.discovery = CommandDiscovery(project)
        self.clock, self.cache_ttl, self.rate_interval = clock, cache_ttl, rate_interval
        self._cache: dict[tuple[str, str], tuple[float, tuple[TerminalSuggestion, ...]]] = {}
        self._last_request = float('-inf')
        self._request_lock = threading.Lock()

    def suggest(self, query: str, cwd: str, cancel: threading.Event,
                recent_commands: tuple[str, ...] = (),
                on_local: Callable[[SuggestionResponse], None] | None = None) -> SuggestionResponse:
        if cancel.is_set():
            return SuggestionResponse((), ())
        inventory = self.discovery.discover()
        local = self._local(query, inventory.commands)
        if on_local and not cancel.is_set():
            on_local(SuggestionResponse(local, (), pending=True))
        if cancel.is_set() or len(query.strip()) < MIN_QUERY:
            return SuggestionResponse(local, ())
        key = (str(Path(cwd)), query.strip().lower())
        now = self.clock()
        cached = self._cache.get(key)
        if cached and now - cached[0] <= self.cache_ttl:
            return SuggestionResponse(local, cached[1])
        if not self._request_lock.acquire(blocking=False):
            return SuggestionResponse(local, (), 'A suggestion request is already running.')
        try:
            now = self.clock()
            if now - self._last_request < self.rate_interval:
                return SuggestionResponse(local, (), 'Please wait before requesting another suggestion.')
            self._last_request = now
            if cancel.is_set():
                return SuggestionResponse(local, ())
            messages = self._messages(query, cwd, inventory, recent_commands)
            try:
                reply = self.provider.chat(self.model, messages, [], context=4096, temperature=0.2)
            except (ProviderError, OSError, TimeoutError) as error:
                return SuggestionResponse(local, (), str(error)[:240])
            if cancel.is_set():
                return SuggestionResponse(local, ())
            if not isinstance(reply, dict) or not isinstance(reply.get('content'), str):
                return SuggestionResponse(local, (), 'The provider returned an invalid suggestion response.')
            result = _parse_suggestions(reply['content'], inventory.commands)
            self._cache[key] = (self.clock(), result)
            if len(self._cache) > 48:
                oldest = min(self._cache, key=lambda entry: self._cache[entry][0])
                self._cache.pop(oldest, None)
            return SuggestionResponse(local, result)
        finally:
            self._request_lock.release()

    @staticmethod
    def _local(query: str, commands: tuple[ProjectCommand, ...]) -> tuple[TerminalSuggestion, ...]:
        needle = query.strip().lower()
        ranked = sorted(commands, key=lambda item: (
            0 if item.command.lower().startswith(needle) else
            1 if needle in item.command.lower() else
            2 if needle in item.detail.lower() else 3,
            item.command,
        ))
        out = []
        for item in ranked:
            if needle not in (item.command + ' ' + item.detail).lower():
                continue
            out.append(TerminalSuggestion(item.command, item.detail or item.category, item.source,
                                          classify_command(item.command, source=item.source)))
            if len(out) == MAX_SUGGESTIONS:
                break
        return tuple(out)

    def _messages(self, query: str, cwd: str, inventory, recent: tuple[str, ...]) -> list[dict]:
        try:
            path = Path(cwd).resolve()
            cwd_text = path.relative_to(self.project.root).as_posix()
        except (ValueError, OSError):
            cwd_text = '[outside project]'
        scripts = '\n'.join(f'- {item.command} [{item.source}]' for item in inventory.commands[:45])
        if len(scripts) > 6000:
            scripts = scripts[:6000] + '\n[truncated]'
        recent_text = '\n'.join('- ' + redact_command_text(x)[:200] for x in recent[-MAX_RECENT:])
        context = {
            'project': self.project.name,
            'cwd_relative_to_project': cwd_text,
            'languages': list(inventory.languages[:10]),
            'frameworks': list(inventory.frameworks[:12]),
            'package_managers': list(inventory.package_managers[:8]),
            'compose_services': list(inventory.compose_services[:20]),
            'available_project_commands': scripts,
            'recent_commands': recent_text,
            'user_input': redact_command_text(query.strip())[:500],
        }
        serialized = json.dumps(context, ensure_ascii=True)
        if len(serialized) > 9000:
            context['available_project_commands'] = scripts[:3000] + '\n[truncated]'
            serialized = json.dumps(context, ensure_ascii=True)
        if len(serialized) > 9000:
            context['available_project_commands'] = context['available_project_commands'][:1000]
            context['recent_commands'] = recent_text[:300]
            serialized = json.dumps(context, ensure_ascii=True)
        return [
            {'role': 'system', 'content': (
                'Recommend at most 3 single-line shell commands for the user input. '
                'Never include secrets, environment assignments, sudo, or commands with control characters. '
                'Do not claim a command exists unless it appears in project commands or follows from supplied stack. '
                'Return only JSON: {"suggestions":[{"command":"...","explanation":"...","source":"..."}]}.'
            )},
            {'role': 'user', 'content': serialized},
        ]


def _parse_suggestions(content: str, commands: tuple[ProjectCommand, ...]) -> tuple[TerminalSuggestion, ...]:
    text = content[:12000].strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.I)
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return ()
    raw = data.get('suggestions', []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return ()
    out: list[TerminalSuggestion] = []
    known = {item.command for item in commands}
    for item in raw:
        if not isinstance(item, dict):
            continue
        command = item.get('command')
        if not isinstance(command, str) or not command.strip() or len(command) > 300:
            continue
        command = command.strip()
        if any(ord(char) < 32 for char in command) or re.search(r'(?<!\w)[A-Za-z_][\w]*\s*=', command):
            continue
        risk = classify_command(command, source=str(item.get('source', '')))
        if risk.blocked:
            continue
        source = (next((known_item.source for known_item in commands if known_item.command == command),
                       'AI suggestion (inferred)'))
        explanation = redact_command_text(str(item.get('explanation') or 'Suggested for your request.'))[:240]
        out.append(TerminalSuggestion(command, explanation, source, risk))
        if len(out) == MAX_SUGGESTIONS:
            break
    return tuple(out)


class DebouncedSuggestions:
    """Coalesce typing events and discard any results made stale by later input."""

    def __init__(self, service: TerminalSuggestionService, deliver: Callable[[SuggestionResponse], None],
                 *, delay: float = 0.7):
        self.service, self.deliver, self.delay = service, deliver, delay
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._cancel = threading.Event()
        self._generation = 0
        self._closed = False

    def request(self, query: str, cwd: str, deliver: Callable[[SuggestionResponse], None] | None = None,
                deliver_local: Callable[[SuggestionResponse], None] | None = None) -> None:
        with self._lock:
            if self._closed:
                return
            self._generation += 1
            generation = self._generation
            self._cancel.set()
            self._cancel = threading.Event()
            cancel = self._cancel
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self.delay, self._run,
                                          (generation, query, cwd, cancel, deliver or self.deliver, deliver_local))
            self._timer.daemon = True
            self._timer.start()

    def _run(self, generation: int, query: str, cwd: str, cancel: threading.Event,
             deliver: Callable[[SuggestionResponse], None],
             deliver_local: Callable[[SuggestionResponse], None] | None) -> None:
        local_callback = None
        if deliver_local:
            def local_callback(response: SuggestionResponse) -> None:
                with self._lock:
                    current = not self._closed and generation == self._generation and not cancel.is_set()
                if current:
                    deliver_local(response)
        if local_callback:
            response = self.service.suggest(query, cwd, cancel, on_local=local_callback)
        else:
            response = self.service.suggest(query, cwd, cancel)
        with self._lock:
            if self._closed or generation != self._generation or cancel.is_set():
                return
        deliver(response)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._generation += 1
            self._cancel.set()
            if self._timer:
                self._timer.cancel()
                self._timer = None
