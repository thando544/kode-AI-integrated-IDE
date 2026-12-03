"""AI model provider adapters. Stage 2.1: Ollama only."""
from __future__ import annotations

from .base import ChatProvider, ChatRequest, ChatResponse, ProviderError, ProviderIdentity
from .config import PROVIDER_DEFAULTS, ProviderConfig, provider_config_from_mapping
from .factory import create_provider, create_provider_from_settings
from .ollama import DEFAULT_OLLAMA_URL, OllamaProvider

__all__ = [
    'ChatProvider',
    'ChatRequest',
    'ChatResponse',
    'DEFAULT_OLLAMA_URL',
    'OllamaProvider',
    'PROVIDER_DEFAULTS',
    'ProviderConfig',
    'ProviderError',
    'ProviderIdentity',
    'create_provider',
    'create_provider_from_settings',
    'provider_config_from_mapping',
]
