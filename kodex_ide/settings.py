"""Remembered preferences: theme, font size, last project. Stored as a small JSON file in the user's config folder."""
from __future__ import annotations

import json
from copy import deepcopy
import os
from pathlib import Path
from typing import Any

from .providers.config import (
    KODEX_PROVIDER_DEFAULTS,
    PROVIDER_DEFAULTS,
    SUPPORTED_PROVIDERS,
)
from .providers.ollama import DEFAULT_OLLAMA_URL

DEFAULTS: dict[str, Any] = {
    'theme': 'system',
    'font_size': 11,
    'last_project': '',
    'show_chat': True,
    'show_explorer': True,
    'terminal_visible': False,
    'pane_explorer_width': 230,
    'pane_assistant_width': 390,
    'pane_terminal_height': 250,
    'provider': PROVIDER_DEFAULTS['provider'],
    'provider_url': PROVIDER_DEFAULTS['provider_url'],
    'model': PROVIDER_DEFAULTS['model'],
    'provider_profiles': {
        'ollama': {
            'provider_url': PROVIDER_DEFAULTS['provider_url'],
            'model': PROVIDER_DEFAULTS['model'],
        },
        'kodex': {
            'provider_url': KODEX_PROVIDER_DEFAULTS['provider_url'],
            'model': KODEX_PROVIDER_DEFAULTS['model'],
        },
    },
}
FONT_MIN, FONT_MAX = 8, 28
PANE_LIMITS = {
    'pane_explorer_width': (180, 520),
    'pane_assistant_width': (300, 680),
    'pane_terminal_height': (150, 700),
}


def default_path() -> Path:
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return base / 'kodex-ide' / 'settings.json'


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        self.values: dict[str, Any] = deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            return  # first run, or a damaged file: keep the defaults

        if not isinstance(stored, dict):
            return

        # Keep legacy top-level provider_url/model as the Ollama preferences.
        legacy_provider = stored.get('provider', DEFAULTS['provider'])
        legacy_url = stored.get('provider_url', DEFAULTS['provider_url'])
        legacy_model = stored.get('model', DEFAULTS['model'])

        for key, default in DEFAULTS.items():
            if key == 'provider_profiles':
                continue
            if isinstance(stored.get(key), type(default)):
                self.values[key] = stored[key]

        self.values['font_size'] = max(
            FONT_MIN, min(FONT_MAX, int(self.values['font_size']))
        )
        for key, (low, high) in PANE_LIMITS.items():
            self.values[key] = max(low, min(high, int(self.values[key])))

        profiles = deepcopy(DEFAULTS['provider_profiles'])
        stored_profiles = stored.get('provider_profiles')

        if isinstance(stored_profiles, dict):
            for provider, saved_profile in stored_profiles.items():
                if provider not in SUPPORTED_PROVIDERS or not isinstance(saved_profile, dict):
                    continue
                for key in ('provider_url', 'model'):
                    value = saved_profile.get(key)
                    if isinstance(value, str) and value:
                        profiles[provider][key] = value

        else:
            # Migrate older settings files: their URL/model belonged to
            # whichever provider was selected when they were saved.
            if legacy_provider in SUPPORTED_PROVIDERS:
                profiles[legacy_provider]['provider_url'] = (
                    str(legacy_url).rstrip('/') or
                    profiles[legacy_provider]['provider_url']
                )
                profiles[legacy_provider]['model'] = str(legacy_model)

        self.values['provider_profiles'] = profiles

        # Preserve the legacy fields instead of replacing them when the
        # user switches to KODEX.
        self.values['provider_url'] = legacy_url
        self.values['model'] = legacy_model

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

        if key in PANE_LIMITS:
            low, high = PANE_LIMITS[key]
            value = max(low, min(high, int(value)))

        if key == 'provider':
            if value not in SUPPORTED_PROVIDERS:
                raise ValueError(f'Unsupported provider {value!r}')

            self.values['provider'] = value
            self.save()
            return

        provider = self.values['provider']

        if key == 'provider_url':
            fallback = (
                KODEX_PROVIDER_DEFAULTS['provider_url']
                if provider == 'kodex'
                else PROVIDER_DEFAULTS['provider_url']
            )
            value = str(value).rstrip('/') or fallback

        if key in ('provider_url', 'model'):
            self.values['provider_profiles'][provider][key] = value

            # Keep the legacy top-level values representing Ollama.
            if provider == 'ollama':
                self.values[key] = value
        else:
            self.values[key] = value

        self.save()

    def set_workspace_layout(self, *, explorer_width: int | None = None,
                             assistant_width: int | None = None,
                             terminal_height: int | None = None) -> None:
        """Persist useful pane dimensions together so splitter drags cause one settings write."""
        values = {
            'pane_explorer_width': explorer_width,
            'pane_assistant_width': assistant_width,
            'pane_terminal_height': terminal_height,
        }
        for key, value in values.items():
            if value is not None:
                low, high = PANE_LIMITS[key]
                self.values[key] = max(low, min(high, int(value)))
        self.save()

    def provider_values(self) -> dict[str, Any]:
        provider = self.get('provider')
        profile = self.values['provider_profiles'][provider]

        return {
            'provider': provider,
            'provider_url': profile['provider_url'],
            'model': profile['model'],
        }
