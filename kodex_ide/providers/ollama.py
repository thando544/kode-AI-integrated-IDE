"""Ollama ChatProvider adapter. Preserves the previous local HTTP behaviour."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .base import ProviderError, ProviderIdentity

DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434'
PROVIDER_ID = 'ollama'


class OllamaProvider:
    """Talks to a local (or reachable) Ollama server using the standard library only."""

    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 300.0):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout

    @property
    def identity(self) -> ProviderIdentity:
        return ProviderIdentity(id=PROVIDER_ID, label='Ollama')

    def models(self) -> list[str]:
        return [item['name'] for item in self._request('/api/tags', timeout=10).get('models', [])]

    def chat(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             context: int = 16384, temperature: float = 0.2) -> dict[str, Any]:
        """Return the Ollama assistant message plus `_stats` for Agent.run."""
        body = self.build_chat_body(model, messages, tools, context, temperature)
        return self.parse_chat_reply(self._request('/api/chat', body))

    def build_chat_body(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                        context: int = 16384, temperature: float = 0.2) -> dict[str, Any]:
        """Request body for /api/chat. Exposed for unit tests without a live server."""
        return {
            'model': model,
            'messages': messages,
            'tools': tools,
            'stream': False,
            'think': False,
            'options': {'num_ctx': context, 'temperature': temperature},
        }

    def parse_chat_reply(self, reply: dict[str, Any]) -> dict[str, Any]:
        """Normalize a /api/chat JSON body into the agent message dict."""
        message = reply.get('message')
        if not isinstance(message, dict):
            raise ProviderError('The model server returned no message.')
        # Keep role/content/tool_calls; Agent.run needs tool_calls unchanged.
        out: dict[str, Any] = {
            'role': message.get('role', 'assistant'),
            'content': message.get('content'),
        }
        if 'tool_calls' in message:
            out['tool_calls'] = message['tool_calls']
        out['_stats'] = {key: reply.get(key) for key in ('total_duration', 'prompt_eval_count', 'eval_count')}
        return out

    def _request(self, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={'Content-Type': 'application/json'},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors='replace')[:300]
            raise ProviderError(f'Model server returned {error.code}: {detail}') from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ProviderError(f'Cannot reach the model server at {self.base_url}: {error}') from error
        except ValueError as error:
            raise ProviderError('The model server returned invalid JSON.') from error
