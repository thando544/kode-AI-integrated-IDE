"""AI model provider adapters. Ollama and KODEX (llama.cpp OpenAI-compatible)."""
from __future__ import annotations

from .base import ChatProvider, ChatRequest, ChatResponse, ProviderError, ProviderIdentity
from .config import KODEX_PROVIDER_DEFAULTS, PROVIDER_DEFAULTS, ProviderConfig, provider_config_from_mapping
from .factory import create_provider, create_provider_from_settings
from .kodex import DEFAULT_KODEX_MODEL, DEFAULT_KODEX_URL, KodexProvider
from .ollama import DEFAULT_OLLAMA_URL, OllamaProvider

__all__ = [
    'ChatProvider',
    'ChatRequest',
    'ChatResponse',
    'DEFAULT_KODEX_MODEL',
    'DEFAULT_KODEX_URL',
    'DEFAULT_OLLAMA_URL',
    'KODEX_PROVIDER_DEFAULTS',
    'KodexProvider',
    'OllamaProvider',
    'PROVIDER_DEFAULTS',
    'ProviderConfig',
    'ProviderError',
    'ProviderIdentity',
    'create_provider',
    'create_provider_from_settings',
    'provider_config_from_mapping',
]
