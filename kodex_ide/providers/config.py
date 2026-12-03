"""Deterministic provider configuration. Compatible with existing Settings JSON."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .kodex import DEFAULT_KODEX_MODEL, DEFAULT_KODEX_URL
from .kodex import PROVIDER_ID as KODEX_PROVIDER_ID
from .ollama import DEFAULT_OLLAMA_URL
from .ollama import PROVIDER_ID as OLLAMA_PROVIDER_ID

SUPPORTED_PROVIDERS = frozenset({OLLAMA_PROVIDER_ID, KODEX_PROVIDER_ID})

# Keys stored in settings.json. Missing keys fall back to these defaults.
# Global default provider remains Ollama until end-to-end KODEX testing completes.
PROVIDER_DEFAULTS: dict[str, Any] = {
    'provider': OLLAMA_PROVIDER_ID,
    'provider_url': DEFAULT_OLLAMA_URL,
    'model': 'qwen3:8b',
}

# Defaults applied when constructing or selecting the KODEX provider explicitly.
KODEX_PROVIDER_DEFAULTS: dict[str, Any] = {
    'provider': KODEX_PROVIDER_ID,
    'provider_url': DEFAULT_KODEX_URL,
    'model': DEFAULT_KODEX_MODEL,
}


@dataclass(frozen=True)
class ProviderConfig:
    """Explicit provider selection for this process."""

    provider: str = OLLAMA_PROVIDER_ID
    base_url: str = DEFAULT_OLLAMA_URL
    model: str = 'qwen3:8b'

    def __post_init__(self) -> None:
        if self.provider not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f'Unsupported provider {self.provider!r}. '
                f'Supported: {", ".join(sorted(SUPPORTED_PROVIDERS))}'
            )


def provider_config_from_mapping(values: dict[str, Any] | None = None) -> ProviderConfig:
    """Build config from a settings-like mapping. Unknown providers raise ValueError."""
    data = dict(PROVIDER_DEFAULTS)
    if values:
        for key in PROVIDER_DEFAULTS:
            if key in values and isinstance(values[key], type(PROVIDER_DEFAULTS[key])):
                data[key] = values[key]
    # If KODEX is selected but URL/model were left at global Ollama defaults, use KODEX defaults.
    if data['provider'] == KODEX_PROVIDER_ID:
        if data['provider_url'] == DEFAULT_OLLAMA_URL:
            data['provider_url'] = DEFAULT_KODEX_URL
        if data['model'] == PROVIDER_DEFAULTS['model']:
            data['model'] = DEFAULT_KODEX_MODEL
    return ProviderConfig(
        provider=str(data['provider']),
        base_url=str(data['provider_url']),
        model=str(data['model']),
    )
