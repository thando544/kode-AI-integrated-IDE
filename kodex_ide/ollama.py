"""Compatibility shim. Prefer kodex_ide.providers. Ollama lives in providers.ollama."""
from __future__ import annotations

from .providers.base import ProviderError
from .providers.ollama import DEFAULT_OLLAMA_URL, OllamaProvider

DEFAULT_URL = DEFAULT_OLLAMA_URL
ModelError = ProviderError
OllamaClient = OllamaProvider

__all__ = ['DEFAULT_URL', 'ModelError', 'OllamaClient', 'OllamaProvider', 'ProviderError']
