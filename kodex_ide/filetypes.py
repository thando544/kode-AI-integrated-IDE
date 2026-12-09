"""File-type badges for the explorer, as plain data. A badge is 1-3 letters on a coloured chip, like the sidebars of other IDEs."""
from __future__ import annotations

from dataclasses import dataclass

# key -> mid-tone colour. The GUI tints the chip with it and lightens or darkens the letters to suit the theme.
PALETTE = {
    'py': '#3d7ab8', 'js': '#c9a400', 'ts': '#3178c6', 'java': '#e07000', 'kt': '#9b5de5', 'cs': '#9355d6', 'c': '#5c8dbc',
    'cpp': '#2d7bbf', 'go': '#00a5c7', 'rs': '#d0693a', 'sh': '#4aa564', 'html': '#e4572e', 'css': '#3b6fe0', 'json': '#b8a000',
    'yaml': '#cb4b6a', 'md': '#5a9bd5', 'sql': '#c77d1a', 'xml': '#d9822b', 'img': '#2eaa8a', 'npm': '#cb3837', 'docker': '#2496ed',
    'git': '#f05033', 'make': '#8a8f98', 'lock': '#8a8f98', 'txt': '#8a8f98', 'other': '#8a8f98',
}


@dataclass(frozen=True)
class Badge:
    text: str
    key: str


BY_EXTENSION = {
    '.py': Badge('PY', 'py'), '.pyw': Badge('PY', 'py'), '.js': Badge('JS', 'js'), '.mjs': Badge('JS', 'js'), '.cjs': Badge('JS', 'js'),
    '.jsx': Badge('JSX', 'js'), '.ts': Badge('TS', 'ts'), '.tsx': Badge('TSX', 'ts'), '.java': Badge('JV', 'java'), '.kt': Badge('KT', 'kt'),
    '.cs': Badge('C#', 'cs'), '.c': Badge('C', 'c'), '.h': Badge('H', 'c'), '.cpp': Badge('C++', 'cpp'), '.cc': Badge('C++', 'cpp'),
    '.hpp': Badge('H++', 'cpp'), '.go': Badge('GO', 'go'), '.rs': Badge('RS', 'rs'), '.sh': Badge('SH', 'sh'), '.bash': Badge('SH', 'sh'),
    '.zsh': Badge('SH', 'sh'), '.html': Badge('</>', 'html'), '.htm': Badge('</>', 'html'), '.css': Badge('CSS', 'css'),
    '.scss': Badge('CSS', 'css'), '.json': Badge('{}', 'json'), '.yml': Badge('YML', 'yaml'), '.yaml': Badge('YML', 'yaml'),
    '.toml': Badge('TML', 'yaml'), '.md': Badge('MD', 'md'), '.sql': Badge('SQL', 'sql'), '.xml': Badge('XML', 'xml'),
    '.png': Badge('IMG', 'img'), '.jpg': Badge('IMG', 'img'), '.jpeg': Badge('IMG', 'img'), '.jpe': Badge('IMG', 'img'),
    '.gif': Badge('IMG', 'img'), '.svg': Badge('SVG', 'img'), '.svgz': Badge('SVG', 'img'),
    '.webp': Badge('IMG', 'img'), '.bmp': Badge('IMG', 'img'), '.tif': Badge('IMG', 'img'),
    '.tiff': Badge('IMG', 'img'), '.avif': Badge('IMG', 'img'), '.heic': Badge('IMG', 'img'),
    '.heif': Badge('IMG', 'img'), '.ico': Badge('ICO', 'img'), '.lock': Badge('LCK', 'lock'),
    '.txt': Badge('TXT', 'txt'), '.log': Badge('LOG', 'txt'), '.sqlite': Badge('DB', 'sql'),
}
IMAGE_EXTENSIONS = frozenset(ext for ext, badge in BY_EXTENSION.items() if badge.key == 'img')
BY_NAME = {
    'dockerfile': Badge('DKR', 'docker'), 'docker-compose.yml': Badge('DKR', 'docker'), 'docker-compose.yaml': Badge('DKR', 'docker'),
    'docker-compose.override.yml': Badge('DKR', 'docker'), 'docker-compose.override.yaml': Badge('DKR', 'docker'),
    'compose.yml': Badge('DKR', 'docker'), 'compose.yaml': Badge('DKR', 'docker'), '.dockerignore': Badge('DKR', 'docker'),
    'makefile': Badge('MK', 'make'), 'justfile': Badge('MK', 'make'), 'cmakelists.txt': Badge('MK', 'make'),
    'package.json': Badge('NPM', 'npm'),
    'package-lock.json': Badge('LCK', 'lock'), 'tsconfig.json': Badge('TS', 'ts'), 'pyproject.toml': Badge('PY', 'py'),
    'requirements.txt': Badge('PY', 'py'), '.gitignore': Badge('GIT', 'git'), '.gitattributes': Badge('GIT', 'git'),
    '.gitmodules': Badge('GIT', 'git'), 'bun.lockb': Badge('LCK', 'lock'), 'pnpm-lock.yaml': Badge('LCK', 'lock'),
    'yarn.lock': Badge('LCK', 'lock'), 'poetry.lock': Badge('LCK', 'lock'), 'cargo.lock': Badge('LCK', 'lock'),
    'license': Badge('LIC', 'txt'), 'readme': Badge('MD', 'md'), 'readme.md': Badge('MD', 'md'), 'pom.xml': Badge('JV', 'java'),
    'build.gradle': Badge('JV', 'java'), 'build.gradle.kts': Badge('KT', 'kt'), 'settings.gradle': Badge('JV', 'java'),
    'settings.gradle.kts': Badge('KT', 'kt'), 'cargo.toml': Badge('RS', 'rs'), 'go.mod': Badge('GO', 'go'),
}

ICON_BY_KEY = {
    'img': 'image-x-generic-symbolic',
    'other': 'text-x-generic-symbolic',
    'txt': 'text-x-generic-symbolic',
    'md': 'text-x-generic-symbolic',
    'docker': 'applications-system-symbolic',
    'npm': 'applications-development-symbolic',
    'git': 'applications-development-symbolic',
    'make': 'applications-development-symbolic',
    'lock': 'changes-prevent-symbolic',
}


def badge_for(name: str) -> Badge:
    lower = name.lower()
    if lower in BY_NAME:
        return BY_NAME[lower]
    if lower.startswith('dockerfile') or lower.startswith('docker-compose.'):
        return Badge('DKR', 'docker')
    if lower.startswith('requirements') and lower.endswith('.txt'):
        return Badge('PY', 'py')
    if lower.startswith('.env'):
        return Badge('ENV', 'txt')
    dot = lower.rfind('.')
    if dot > 0 and lower[dot:] in BY_EXTENSION:
        return BY_EXTENSION[lower[dot:]]
    return Badge('', 'other')


def icon_for(name: str) -> str:
    """Return an installed Adwaita symbolic icon for a recognized file class."""
    badge = badge_for(name)
    return ICON_BY_KEY.get(badge.key, 'applications-development-symbolic')


def _channels(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def mix(color: str, other: str, amount: float) -> str:
    """Blend color toward other by amount (0 keeps color, 1 gives other)."""
    first, second = _channels(color), _channels(other)
    blended = (round(a + (b - a) * amount) for a, b in zip(first, second))
    return '#{:02x}{:02x}{:02x}'.format(*blended)


def letters_color(key: str, dark_theme: bool) -> str:
    """Badge letter colour: lighter on dark themes, deeper on light themes, so they stay readable on the tinted chip."""
    base = PALETTE[key]
    return mix(base, '#ffffff', 0.35) if dark_theme else mix(base, '#000000', 0.38)
