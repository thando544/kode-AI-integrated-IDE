"""Provider-independent AI communication contract.

The agent loop speaks only this surface: list models, send messages with tool
definitions, receive assistant text and tool calls, and handle provider errors.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class ProviderError(Exception):
    """The configured model provider could not answer. Safe to show in the UI."""


@dataclass(frozen=True)
class ProviderIdentity:
    """Stable id and human label for a configured provider backend."""

    id: str
    label: str


@dataclass
class ChatRequest:
    """One non-streaming chat turn. Messages keep the existing agent dict shape."""

    model: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    context: int = 16384
    temperature: float = 0.2


@dataclass
class ChatResponse:
    """Normalized assistant reply. Matches the fields Agent.run already consumes."""

    role: str
    content: str | None
    tool_calls: list[dict[str, Any]] | None = None
    stats: dict[str, Any] = field(default_factory=dict)

    def as_agent_message(self) -> dict[str, Any]:
        """Dict shape historically returned by OllamaClient.chat for Agent.run."""
        message: dict[str, Any] = {'role': self.role, 'content': self.content}
        if self.tool_calls:
            message['tool_calls'] = self.tool_calls
        if self.stats:
            message['_stats'] = self.stats
        return message


@runtime_checkable
class ChatProvider(Protocol):
    """Minimal provider surface used by the agent and model pickers."""

    @property
    def identity(self) -> ProviderIdentity:
        ...

    def models(self) -> list[str]:
        """Installed or available model ids for this provider."""
        ...

    def chat(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             context: int = 16384, temperature: float = 0.2) -> dict[str, Any]:
        """Return an agent-compatible assistant message dict (role/content/tool_calls/_stats)."""
        ...
