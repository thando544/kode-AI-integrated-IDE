"""KODEX ChatProvider — llama.cpp OpenAI-compatible HTTP API."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .base import ProviderError, ProviderIdentity

DEFAULT_KODEX_URL = 'http://127.0.0.1:9931/v1'
DEFAULT_KODEX_MODEL = 'ggml-org/Qwen3-Coder-30B-A3B-Instruct-GGUF:Q4_K_M'
PROVIDER_ID = 'kodex'


class KodexProvider:
    """Talks to an OpenAI-compatible llama.cpp server; branded as KODEX."""

    context_limit = 8192
    
    def __init__(self, base_url: str = DEFAULT_KODEX_URL, timeout: float = 300.0):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout

    @property
    def identity(self) -> ProviderIdentity:
        return ProviderIdentity(id=PROVIDER_ID, label='KODEX')

    def models(self) -> list[str]:
        payload = self._request('/models', timeout=10)
        data = payload.get('data')
        if not isinstance(data, list):
            raise ProviderError('The model server returned no model list.')
        names: list[str] = []
        for item in data:
            if isinstance(item, dict) and item.get('id'):
                names.append(str(item['id']))
        return names

    def chat(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             context: int = 16384, temperature: float = 0.2) -> dict[str, Any]:
        """Return an agent-compatible assistant message (role/content/tool_calls/_stats)."""
        body = self.build_chat_body(model, messages, tools, context, temperature)
        return self.parse_chat_reply(self._request('/chat/completions', body))

    def build_chat_body(self, model: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                        context: int = 16384, temperature: float = 0.2) -> dict[str, Any]:
        """OpenAI-compatible /chat/completions body. ``context`` is accepted for protocol parity."""
        del context  
        body: dict[str, Any] = {
            'model': model,
            'messages': self.normalize_messages(messages),
            'temperature': temperature,
            'stream': False,
        }
        if tools:
            body['tools'] = tools
        return body

    def parse_chat_reply(self, reply: dict[str, Any]) -> dict[str, Any]:
        """Normalize an OpenAI chat.completion JSON body into the agent message dict."""
        choices = reply.get('choices')
        if not isinstance(choices, list) or not choices:
            raise ProviderError('The model server returned no choices.')
        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderError('The model server returned an invalid choice.')
        message = first.get('message')
        if not isinstance(message, dict):
            raise ProviderError('The model server returned no message.')
        out: dict[str, Any] = {
            'role': message.get('role', 'assistant'),
            'content': message.get('content'),
        }
        raw_calls = message.get('tool_calls')
        if isinstance(raw_calls, list) and raw_calls:
            out['tool_calls'] = [self._normalize_tool_call(call) for call in raw_calls]
        usage = reply.get('usage') if isinstance(reply.get('usage'), dict) else {}
        stats = {
            key: usage[key]
            for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')
            if key in usage
        }
        if stats:
            out['_stats'] = stats
        return out

    def normalize_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Translate agent/Ollama tool history into OpenAI-compatible messages.

        Assistant tool_calls receive deterministic ids when missing. Subsequent
        ``role=tool`` messages (with ``tool_name``) are paired in order to those
        ids. Name mismatches or unpaired calls/results raise ProviderError.
        """
        out: list[dict[str, Any]] = []
        pending: list[tuple[str, str]] = []
        reserved_ids = self._explicit_tool_call_ids(messages)
        used_ids: set[str] = set()
        call_seq = 0

        for message in messages:
            if not isinstance(message, dict):
                raise ProviderError('Conversation history contains a non-object message.')
            role = message.get('role')
            tool_calls = message.get('tool_calls')

            if role == 'assistant' and tool_calls:
                if pending:
                    raise ProviderError(
                        'Conversation history has assistant tool calls still waiting for results.'
                    )
                if not isinstance(tool_calls, list):
                    raise ProviderError('Assistant tool_calls must be a list.')
                normalized_calls: list[dict[str, Any]] = []
                for call in tool_calls:
                    if not isinstance(call, dict):
                        raise ProviderError('Each tool_call must be an object.')
                    function = call.get('function') if isinstance(call.get('function'), dict) else {}
                    name = str(function.get('name') or '').strip()
                    if not name:
                        raise ProviderError('Assistant tool call is missing a function name.')
                    raw_id = call.get('id')
                    if raw_id is None or str(raw_id) == '':
                        while True:
                            call_id = f'call_{call_seq}'
                            call_seq += 1
                            if call_id not in reserved_ids and call_id not in used_ids:
                                break
                    else:
                        call_id = str(raw_id)
                        if call_id in used_ids:
                            raise ProviderError(f'Duplicate tool call id {call_id!r}.')
                    used_ids.add(call_id)
                    args = function.get('arguments', {})
                    if isinstance(args, dict):
                        args_out: Any = json.dumps(args, separators=(',', ':'))
                    elif isinstance(args, str):
                        args_out = args
                    else:
                        args_out = json.dumps({}, separators=(',', ':'))
                    normalized_calls.append({
                        'id': call_id,
                        'type': 'function',
                        'function': {'name': name, 'arguments': args_out},
                    })
                    pending.append((call_id, name))
                entry: dict[str, Any] = {
                    'role': 'assistant',
                    'content': message.get('content'),
                    'tool_calls': normalized_calls,
                }
                out.append(entry)
                continue

            if role == 'tool':
                tool_name = str(message.get('tool_name') or '').strip()
                if not tool_name:
                    raise ProviderError('Tool result is missing tool_name.')
                if not pending:
                    raise ProviderError(
                        f'Tool result for {tool_name} has no matching pending tool call.'
                    )
                call_id, expected_name = pending.pop(0)
                if tool_name != expected_name:
                    raise ProviderError(
                        f'Tool result name {tool_name!r} does not match pending '
                        f'tool call {expected_name!r} ({call_id}).'
                    )
                out.append({
                    'role': 'tool',
                    'tool_call_id': call_id,
                    'content': message.get('content') if message.get('content') is not None else '',
                })
                continue

            
            cleaned: dict[str, Any] = {'role': role, 'content': message.get('content')}
            out.append(cleaned)

        if pending:
            waiting = ', '.join(f'{name or "?"} ({call_id})' for call_id, name in pending)
            raise ProviderError(f'Assistant tool call(s) missing results: {waiting}')
        return out

    def _explicit_tool_call_ids(self, messages: list[dict[str, Any]]) -> set[str]:
        """IDs already present on assistant tool calls. Duplicates are rejected."""
        seen: set[str] = set()
        for message in messages:
            if not isinstance(message, dict) or message.get('role') != 'assistant':
                continue
            tool_calls = message.get('tool_calls')
            if not isinstance(tool_calls, list):
                continue
            for call in tool_calls:
                if not isinstance(call, dict):
                    continue
                raw_id = call.get('id')
                if raw_id is None or str(raw_id) == '':
                    continue
                call_id = str(raw_id)
                if call_id in seen:
                    raise ProviderError(f'Duplicate tool call id {call_id!r}.')
                seen.add(call_id)
        return seen

    def _normalize_tool_call(self, call: Any) -> dict[str, Any]:
        if not isinstance(call, dict):
            raise ProviderError('Each tool_call in the reply must be an object.')
        function = call.get('function') if isinstance(call.get('function'), dict) else {}
        args = function.get('arguments', {})
        if isinstance(args, str):
            try:
                parsed = json.loads(args)
            except ValueError as error:
                raise ProviderError(f'Tool call arguments are not valid JSON: {error}') from error
            if not isinstance(parsed, dict):
                raise ProviderError('Tool call arguments must be a JSON object.')
            args = parsed
        elif not isinstance(args, dict):
            raise ProviderError('Tool call arguments must be a JSON object or a JSON object string.')
        out: dict[str, Any] = {
            'function': {
                'name': function.get('name') or '',
                'arguments': args,
            },
        }
        if call.get('id'):
            out['id'] = call['id']
        if call.get('type'):
            out['type'] = call['type']
        return out

    def _request(self, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        if not path.startswith('/'):
            path = '/' + path
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={'Content-Type': 'application/json'},
            method='POST' if body is not None else 'GET',
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                payload = json.loads(response.read())
            if not isinstance(payload, dict):
                raise ProviderError('The model server returned JSON that is not an object.')
            return payload
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors='replace')[:300]
            raise ProviderError(f'Model server returned {error.code}: {detail}') from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ProviderError(f'Cannot reach the model server at {self.base_url}: {error}') from error
        except ValueError as error:
            raise ProviderError('The model server returned invalid JSON.') from error
