"""Remembered preferences: theme, font size, last project. Stored as a small JSON file in the user's config folder."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .providers.config import PROVIDER_DEFAULTS, SUPPORTED_PROVIDERS
from .providers.ollama import DEFAULT_OLLAMA_URL

DEFAULTS: dict[str, Any] = {
    'theme': 'system',
    'font_size': 11,
    'last_project': '',
    'show_chat': True,
    # Provider selection. Missing keys in old settings.json keep these defaults (still Ollama).
    'provider': PROVIDER_DEFAULTS['provider'],
    'provider_url': PROVIDER_DEFAULTS['provider_url'],
    'model': PROVIDER_DEFAULTS['model'],
}
FONT_MIN, FONT_MAX = 8, 28


def default_path() -> Path:
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'kodex-ide' / 'settings.json'


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        self.values: dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            return  # first run, or a damaged file: keep the defaults
        if isinstance(stored, dict):
            for key, default in DEFAULTS.items():
                if isinstance(stored.get(key), type(default)):
                    self.values[key] = stored[key]
        self.values['font_size'] = max(FONT_MIN, min(FONT_MAX, int(self.values['font_size'])))

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(self.values, indent=2), encoding='utf-8')
            os.replace(temporary, self.path)
        except OSError:
            pass  # preferences are a convenience; never crash because they could not be saved

    def get(self, key: str) -> Any:
        return self.values[key]

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        if key == 'font_size':
            value = max(FONT_MIN, min(FONT_MAX, int(value)))
        if key == 'provider' and value not in SUPPORTED_PROVIDERS:
            raise ValueError(f'Unsupported provider {value!r}')
        if key == 'provider_url':
            value = str(value).rstrip('/') or DEFAULT_OLLAMA_URL
        self.values[key] = value
        self.save()

    def provider_values(self) -> dict[str, Any]:
        """Subset used to construct a ChatProvider."""
        return {
            'provider': self.get('provider'),
            'provider_url': self.get('provider_url'),
            'model': self.get('model'),
        }
