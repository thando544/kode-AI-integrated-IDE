"""Connects the agent (background thread) to the UI (main thread)."""
from __future__ import annotations

import threading
from typing import Any, Callable

from gi.repository import GLib

from .agent import Agent, AgentEvent
from .providers import ChatProvider
from .safety import Project
from .sessions import SessionLog
from .tools import Toolbox
from .ui_chat import ChatPanel


class Controller:
    def __init__(self, provider: ChatProvider, chat: ChatPanel, show_file: Callable[..., None], reload_tree: Callable[[], None],
                 edit_guard: Callable[[str], str | None] | None = None, on_assistant_edit: Callable[[str], None] | None = None,
                 model: str = 'qwen3:8b', editor_context: Callable[[], str] | None = None):
        self.provider = self.client = provider
        self.chat = chat
        self.show_file, self.reload_tree = show_file, reload_tree
        # edit_guard runs on the agent thread and only reads state. on_assistant_edit runs on the UI thread.
        self.edit_guard, self.on_assistant_edit = edit_guard, on_assistant_edit
        self.model = model
        self.editor_context = editor_context
        self.chat.set_model(model)
        self.project: Project | None = None
        self.log: SessionLog | None = None
        self.agent: Agent | None = None
        self.busy = False

    def set_project(self, project: Project) -> None:
        self.project = project
        self.log = SessionLog(project=project.name)
        self.agent = None

    def set_provider(self, provider: ChatProvider) -> None:
        if self.busy:
            raise RuntimeError('Cannot switch providers while a request is running.')

        self.provider = self.client = provider
        self.agent = None

    def set_model(self, model: str) -> None:
        self.model = model
        self.chat.set_model(model)
        self.agent = None  # a new model starts a fresh conversation

    def new_conversation(self) -> None:
        if self.busy:
            self.stop()
        self.agent = None

    def send(self, text: str) -> None:
        if self.project is None:
            self.chat.notice('Open a project folder first.')
            return
        if self.busy:
            return
        if self.agent is None:
            self.agent = Agent(self.provider, self.model, Toolbox(self.project), self._approve, self._on_event, log=self.log,
                               edit_guard=self.edit_guard)
        self.chat.user(text)
        # Capture GTK editor state on the main thread, never from the worker.
        ide_context = self.editor_context() if self.editor_context else None
        self.busy = True
        self.chat.set_busy(True)
        agent = self.agent

        def work() -> None:
            try:
                if ide_context:
                    agent.run(text, ide_context=ide_context)
                else:
                    agent.run(text)
            finally:
                GLib.idle_add(self._finished)

        threading.Thread(target=work, daemon=True).start()

    def stop(self) -> None:
        if self.agent:
            self.agent.stop()

    def _finished(self) -> bool:
        self.busy = False
        self.chat.set_busy(False)
        return False

    def _approve(self, name: str, args: dict[str, Any], preview: str) -> bool:
        """Runs on the agent thread: show the card on the UI thread, then wait for the click."""
        decision = threading.Event()
        answer = {'allowed': False}

        def reply(allowed: bool) -> None:
            answer['allowed'] = allowed
            decision.set()

        title = f'{name} {args.get("path", args.get("check", ""))}'.strip()
        GLib.idle_add(self.chat.approval, title, preview, reply)
        while not decision.wait(0.25):
            if self.agent and self.agent.stop_requested:
                return False
        return answer['allowed']

    def _on_event(self, event: AgentEvent) -> None:
        GLib.idle_add(self._show_event, event)

    def _show_event(self, event: AgentEvent) -> bool:
        if event.kind == 'assistant':
            self.chat.assistant(event.text)
        elif event.kind == 'tool_call':
            self._show_tool_call(event.text, event.data.get('args', {}))
        elif event.kind == 'tool_result':
            self._show_result(event.text, event.data.get('result', {}))
        elif event.kind == 'error':
            self.chat.notice(event.text)
        elif event.kind == 'done' and event.text.startswith(('Stopped', 'Stopped after')):
            self.chat.info(event.text)
        return False

    def _show_result(self, name: str, result: dict[str, Any]) -> None:
        self.chat.step_result(name, result)
        if 'error' not in result and name in ('edit_file', 'create_file'):
            changed = str(result.get('edited') or result.get('created'))
            (self.on_assistant_edit or self.show_file)(changed)
            if name == 'create_file':
                self.reload_tree()

    def _show_tool_call(self, name: str, args: dict[str, Any]) -> None:
        self.chat.step(name, args)
        path = args.get('path')
        if name == 'read_file' and isinstance(path, str):
            try:
                first = int(args.get('start') or 1)
                last = int(args.get('end') or first + 199)
            except (TypeError, ValueError):
                first, last = 1, 200
            self.show_file(path, first, min(last, first + 199))
