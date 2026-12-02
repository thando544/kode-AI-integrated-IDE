"""Session logging. Each run is saved as JSON Lines so you can review it and later use it for training."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

DEFAULT_DIR = Path(__file__).resolve().parent.parent / 'data' / 'sessions'


class SessionLog:
    def __init__(self, directory: Path = DEFAULT_DIR, project: str = ''):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}.jsonl'
        self.project = project
        self._write({'kind': 'session_start', 'project': project})

    def _write(self, record: dict[str, Any]) -> None:
        record = {'time': time.time(), **record}
        with self.path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    def __call__(self, record: dict[str, Any]) -> None:
        self._write(record)
