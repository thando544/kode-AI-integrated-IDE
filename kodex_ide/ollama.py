"""Minimal Ollama client using only the standard library."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

DEFAULT_URL = 'http://127.0.0.1:11434'


class ModelError(Exception):
    """The model server could not answer."""


class OllamaClient:
    def __init__(self, base_url: str = DEFAULT_URL, timeout: float = 300.0):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout

    def _request(self, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors='replace')[:300]
            raise ModelError(f'Model server returned {error.code}: {detail}') from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ModelError(f'Cannot reach the model server at {self.base_url}: {error}') from error
        except ValueError as error:
            raise ModelError('The model server returned invalid JSON.') from error

    def models(self) -> list[str]:
        return [item['name'] for item in self._request('/api/tags', timeout=10).get('models', [])]

    def chat(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], context: int = 16384,
             temperature: float = 0.2) -> dict[str, Any]:
        reply = self._request('/api/chat', {
            'model': model, 'messages': messages, 'tools': tools, 'stream': False, 'think': False,
            'options': {'num_ctx': context, 'temperature': temperature},
        })
        message = reply.get('message')
        if not isinstance(message, dict):
            raise ModelError('The model server returned no message.')
        message['_stats'] = {key: reply.get(key) for key in ('total_duration', 'prompt_eval_count', 'eval_count')}
        return message
