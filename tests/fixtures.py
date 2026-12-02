import json
from pathlib import Path

from kodex_ide.safety import Project


def make_project(root: Path) -> Project:
    (root / 'src').mkdir()
    (root / 'src' / 'app.py').write_text('def hello():\n    return "hi"\n\n\ndef bye():\n    return "bye"\n')
    (root / 'README.md').write_text('# Demo\nA demo project.\n')
    (root / 'package.json').write_text(json.dumps({'name': 'demo', 'scripts': {'test': 'echo ok'}}))
    (root / '.env').write_text('TOKEN=supersecret\n')
    (root / '.env.example').write_text('TOKEN=\n')
    (root / 'node_modules').mkdir()
    (root / 'node_modules' / 'dep.js').write_text('hello dep\n')
    return Project(root)
