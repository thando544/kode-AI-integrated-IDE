"""Construct the configured ChatProvider. Stage 2.1 supports Ollama only."""
from __future__ import annotations

from .base import ChatProvider
from .config import ProviderConfig, provider_config_from_mapping
from .ollama import PROVIDER_ID, OllamaProvider


def create_provider(config: ProviderConfig | None = None) -> ChatProvider:
    cfg = config or ProviderConfig()
    if cfg.provider == PROVIDER_ID:
        return OllamaProvider(base_url=cfg.base_url)
    raise ValueError(f'No adapter registered for provider {cfg.provider!r}')


def create_provider_from_settings(values: dict) -> ChatProvider:
    return create_provider(provider_config_from_mapping(values))
