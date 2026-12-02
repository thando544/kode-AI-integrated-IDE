"""Typing helpers as pure functions (no GUI): auto-indent, Tab and Shift+Tab, line comments."""
from __future__ import annotations

INDENT = '    '
OPENERS = (':', '{', '(', '[')
COMMENT_PREFIX = {
    'Python': '# ', 'Shell': '# ', 'YAML': '# ', 'Ruby': '# ',
    'JavaScript': '// ', 'Java': '// ', 'C#': '// ', 'C': '// ', 'C++': '// ', 'Go': '// ', 'Rust': '// ', 'SQL': '-- ',
}


def leading_space(line: str) -> str:
    return line[:len(line) - len(line.lstrip(' \t'))]


def indent_after_newline(line_before_cursor: str) -> str:
    """Whitespace to insert after Enter: keep the current indent, and go one level deeper after ':' '{' '(' '['."""
    base = leading_space(line_before_cursor)
    stripped = line_before_cursor.rstrip()
    if stripped.endswith(OPENERS):
        return base + INDENT
    return base


def tab_insert(column: int) -> str:
    """Spaces to reach the next 4-column stop."""
    return ' ' * (len(INDENT) - column % len(INDENT))


def indent_lines(lines: list[str]) -> list[str]:
    return [(INDENT + line) if line.strip() else line for line in lines]


def dedent_lines(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        if line.startswith('\t'):
            out.append(line[1:])
        else:
            remove = min(len(INDENT), len(line) - len(line.lstrip(' ')))
            out.append(line[remove:])
    return out


def toggle_comment(lines: list[str], language: str | None) -> list[str]:
    """Comment every non-blank line, or uncomment them all when they are all commented already."""
    prefix = COMMENT_PREFIX.get(language or '')
    if prefix is None:
        return lines
    marker = prefix.rstrip()
    filled = [line for line in lines if line.strip()]
    if filled and all(line.lstrip().startswith(marker) for line in filled):
        out = []
        for line in lines:
            body = line.lstrip()
            if body.startswith(prefix):
                out.append(leading_space(line) + body[len(prefix):])
            elif body.startswith(marker):
                out.append(leading_space(line) + body[len(marker):])
            else:
                out.append(line)
        return out
    shallowest = min((len(leading_space(line)) for line in filled), default=0)
    return [(line[:shallowest] + prefix + line[shallowest:]) if line.strip() else line for line in lines]
