"""Deterministic provider configuration. Compatible with existing Settings JSON."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ollama import DEFAULT_OLLAMA_URL, PROVIDER_ID

SUPPORTED_PROVIDERS = frozenset({PROVIDER_ID})

# Keys stored in settings.json. Missing keys fall back to these defaults.
PROVIDER_DEFAULTS: dict[str, Any] = {
    'provider': PROVIDER_ID,
    'provider_url': DEFAULT_OLLAMA_URL,
    'model': 'qwen3:8b',
}


@dataclass(frozen=True)
class ProviderConfig:
    """Explicit provider selection for this process."""

    provider: str = PROVIDER_ID
    base_url: str = DEFAULT_OLLAMA_URL
    model: str = 'qwen3:8b'

    def __post_init__(self) -> None:
        if self.provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f'Unsupported provider {self.provider!r}. Supported: {", ".join(sorted(SUPPORTED_PROVIDERS))}')


def provider_config_from_mapping(values: dict[str, Any] | None = None) -> ProviderConfig:
    """Build config from a settings-like mapping. Unknown providers raise ValueError."""
    data = dict(PROVIDER_DEFAULTS)
    if values:
        for key in PROVIDER_DEFAULTS:
            if key in values and isinstance(values[key], type(PROVIDER_DEFAULTS[key])):
                data[key] = values[key]
    return ProviderConfig(
        provider=str(data['provider']),
        base_url=str(data['provider_url']),
        model=str(data['model']),
    )
