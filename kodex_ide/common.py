"""Shared helpers for the tool modules."""
from __future__ import annotations

from pathlib import Path
from typing import Any

MAX_READ_LINES = 200
MAX_LINE_CHARS = 400
MAX_READ_BYTES = 1_048_576


class ToolError(Exception):
    """A tool refused or failed. The message is returned to the model so it can adapt."""


def clip(text: str, limit: int = MAX_LINE_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + '…'


def int_arg(value: Any, default: int, low: int, high: int) -> int:
    if value is None or value == '':
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise ToolError('A number was expected.') from error
    if not low <= number <= high:
        raise ToolError(f'Choose a number from {low} to {high}.')
    return number


def read_text(path: Path) -> str:
    if not path.is_file():
        raise ToolError('That is not a file.')
    if path.stat().st_size > MAX_READ_BYTES:
        raise ToolError('That file is larger than 1 MiB.')
    data = path.read_bytes()
    if b'\0' in data:
        raise ToolError('That file is not text.')
    return data.decode('utf-8', errors='replace')
