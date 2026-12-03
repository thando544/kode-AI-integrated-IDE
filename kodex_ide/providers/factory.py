"""Construct the configured ChatProvider."""
from __future__ import annotations

from .base import ChatProvider
from .config import ProviderConfig, provider_config_from_mapping
from .kodex import DEFAULT_KODEX_URL
from .kodex import PROVIDER_ID as KODEX_PROVIDER_ID
from .kodex import KodexProvider
from .ollama import DEFAULT_OLLAMA_URL
from .ollama import PROVIDER_ID as OLLAMA_PROVIDER_ID
from .ollama import OllamaProvider


def create_provider(config: ProviderConfig | None = None) -> ChatProvider:
    cfg = config or ProviderConfig()
    if cfg.provider == OLLAMA_PROVIDER_ID:
        return OllamaProvider(base_url=cfg.base_url)
    if cfg.provider == KODEX_PROVIDER_ID:
        base_url = cfg.base_url
        if base_url == DEFAULT_OLLAMA_URL:
            base_url = DEFAULT_KODEX_URL
        return KodexProvider(base_url=base_url)
    raise ValueError(f'No adapter registered for provider {cfg.provider!r}')


def create_provider_from_settings(values: dict) -> ChatProvider:
    return create_provider(provider_config_from_mapping(values))
