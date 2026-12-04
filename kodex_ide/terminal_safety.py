"""Risk classification for commands shown by terminal suggestions."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandRisk:
    level: str
    reason: str
    requires_confirmation: bool
    blocked: bool = False


def required_confirmations(risk: CommandRisk) -> int:
    """Count explicit UI approvals required before a command can be copied."""
    if risk.blocked:
        return 0
    if risk.level in {'production', 'destructive'}:
        return 2
    return 1


_PRIVILEGE = re.compile(r"(?i)\b(?:sudo(?:edit)?|doas|pkexec|run0|su|runuser|setpriv)\b")
_PRODUCTION = re.compile(
    r"(?i)\b(?:prod|production|deploy|deployment|release|publish|terraform apply|kubectl apply|helm (?:upgrade|install))\b"
)
_DESTRUCTIVE = re.compile(
    r"(?i)(?:\brm\b|\brmdir\b|\bgit\s+reset\s+--hard\b|\bgit\s+clean\b|"
    r"\bdocker\s+(?:system|volume|container)\s+prune\b|\bdocker\s+compose\s+down\b|\bkubectl\s+delete\b|"
    r"\bterraform\s+destroy\b|\bmkfs(?:\.[\w]+)?\b|\bdd\s+if=|"
    r"\b(?:drop|truncate)\s+(?:database|table)\b|\bshutdown\b|\breboot\b)"
)


def classify_command(command: str, *, source: str = '') -> CommandRisk:
    if not command.strip() or any(ord(char) < 32 for char in command):
        return CommandRisk('invalid', 'Command contains no text or control characters.', True, True)
    if _PRIVILEGE.search(command):
        return CommandRisk('privileged', 'Privilege escalation is not suggested.', True, True)
    combined = f'{command} {source}'
    if _PRODUCTION.search(combined):
        return CommandRisk('production', 'This may deploy, publish, or affect production.', True)
    if _DESTRUCTIVE.search(command):
        return CommandRisk('destructive', 'This command can delete or irreversibly change data.', True)
    try:
        shlex.split(command)
    except ValueError:
        return CommandRisk('review', 'Review the command syntax before using it.', True)
    return CommandRisk('normal', 'Review the command before using it.', True)
