"""Temporary unfamiliar-looking repositories for intelligence tests and benchmarks."""
from __future__ import annotations

import json
from pathlib import Path

from kodex_ide.safety import Project


def make_fastapi_shop(root: Path) -> Project:
    """Small FastAPI-style shop service with routes, DB usage, tests and migrations."""
    (root / 'app').mkdir(parents=True)
    (root / 'app' / 'services').mkdir()
    (root / 'app' / 'db').mkdir()
    (root / 'alembic' / 'versions').mkdir(parents=True)
    (root / 'tests').mkdir()
    (root / 'node_modules' / 'leftpad').mkdir(parents=True)
    (root / '.git').mkdir()

    (root / 'README.md').write_text('# Shop API\nDemo store service.\n')
    (root / 'pyproject.toml').write_text(
        '[project]\n'
        'name = "shop-api"\n'
        'version = "0.1.0"\n'
        'dependencies = ["fastapi>=0.110", "sqlalchemy>=2.0", "uvicorn", "httpx"]\n'
        '[project.optional-dependencies]\n'
        'dev = ["pytest>=8.0"]\n'
        '[project.scripts]\n'
        'shop-api = "app.main:app"\n'
    )
    (root / 'app' / '__init__.py').write_text('')
    (root / 'app' / 'main.py').write_text(
        'from fastapi import FastAPI\n'
        'from app.services.orders import OrderService\n'
        'from app.db.session import get_session\n'
        '\n'
        'app = FastAPI(title="shop")\n'
        'service = OrderService()\n'
        '\n'
        '@app.get("/health")\n'
        'def health():\n'
        '    return {"ok": True}\n'
        '\n'
        '@app.post("/orders")\n'
        'def create_order(payload: dict):\n'
        '    session = get_session()\n'
        '    return service.create(session, payload)\n'
        '\n'
        'if __name__ == "__main__":\n'
        '    raise SystemExit("use uvicorn app.main:app")\n'
    )
    (root / 'app' / 'services' / 'orders.py').write_text(
        'class OrderService:\n'
        '    def create(self, session, payload):\n'
        '        session.execute("insert into orders values (1)")\n'
        '        return {"id": 1, **payload}\n'
    )
    (root / 'app' / 'db' / 'session.py').write_text(
        'from sqlalchemy import create_engine\n'
        'from sqlalchemy.orm import Session\n'
        '\n'
        'engine = create_engine("sqlite:///shop.db")\n'
        '\n'
        'def get_session():\n'
        '    return Session(engine)\n'
    )
    (root / 'alembic' / 'versions' / '0001_create_orders.py').write_text(
        '"""create orders\n\nRevision ID: 0001\n"""\n'
        'def upgrade():\n'
        '    pass\n'
    )
    (root / 'tests' / 'test_health.py').write_text(
        'def test_health_shape():\n'
        '    assert {"ok": True}["ok"] is True\n'
    )
    (root / '.env').write_text('SECRET=do-not-read\n')
    (root / '.env.example').write_text('SECRET=\n')
    (root / 'node_modules' / 'leftpad' / 'index.js').write_text('module.exports = x => x\n')
    (root / '.git' / 'config').write_text('[core]\n')
    return Project(root)


def make_express_api(root: Path) -> Project:
    (root / 'src').mkdir(parents=True)
    (root / 'src' / 'routes').mkdir()
    (root / 'test').mkdir()
    (root / 'package.json').write_text(json.dumps({
        'name': 'billing-api',
        'main': 'src/server.js',
        'scripts': {'start': 'node src/server.js', 'test': 'node --test'},
        'dependencies': {'express': '^4.19.0', 'pg': '^8.0.0'},
        'devDependencies': {'jest': '^29.0.0'},
    }, indent=2))
    (root / 'src' / 'server.js').write_text(
        "const express = require('express');\n"
        "const { ordersRouter } = require('./routes/orders');\n"
        "const app = express();\n"
        "app.use('/orders', ordersRouter);\n"
        "app.get('/health', (req, res) => res.json({ ok: true }));\n"
        "app.listen(3000, () => {});\n"
        "module.exports = { app };\n"
    )
    (root / 'src' / 'routes' / 'orders.js').write_text(
        "const express = require('express');\n"
        "const ordersRouter = express.Router();\n"
        "ordersRouter.get('/', async (req, res) => {\n"
        "  res.json([]);\n"
        "});\n"
        "module.exports = { ordersRouter };\n"
    )
    (root / 'test' / 'health.test.js').write_text("test('health', () => {});\n")
    return Project(root)


def make_malformed_and_odd(root: Path) -> Project:
    (root / 'weird deep' / 'nested').mkdir(parents=True)
    (root / 'package.json').write_text('{not-json')
    (root / 'pyproject.toml').write_text('this is not = toml [[[')
    (root / 'weird deep' / 'nested' / 'tool.py').write_text('print("hi")\n')
    (root / 'notes.txt').write_text('plain\n')
    return Project(root)
