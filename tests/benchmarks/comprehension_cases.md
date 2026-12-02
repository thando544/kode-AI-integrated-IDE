# KODEX Phase 1 — Repository Comprehension Benchmark

These cases exercise **read-only** repository intelligence. They do not require a model.

## How to run

From the KODEX IDE repo:

```bash
# Build a temporary fixture (Python example uses the test helper shape)
python3 - <<'PY'
from pathlib import Path
import tempfile
from tests.intelligence_fixtures import make_fastapi_shop, make_express_api
base = Path(tempfile.mkdtemp(prefix='kodex-bench-'))
make_fastapi_shop(base / 'shop')
make_express_api(base / 'billing')
print(base)
PY

# Deterministic analysis (no Ollama, no workspace mutation)
python3 -m kodex_ide.cli /path/to/shop --analyze --format text
python3 -m kodex_ide.cli /path/to/shop --analyze --format json --out /tmp/shop-report.json
python3 -m kodex_ide.cli /path/to/billing --analyze --format text
```

Optional model-assisted probe (still should call `project_overview` / `architecture_report` first):

```bash
python3 -m kodex_ide.cli /path/to/shop "Summarise this repository architecture with evidence." --max-steps 8
```

## Case A — FastAPI shop (`make_fastapi_shop`)

Expected verified findings:

1. Technologies include Python, FastAPI, SQLAlchemy.
2. Entry evidence includes `app/main.py` (FastAPI app and/or `__main__`) and/or `pyproject.toml` script.
3. Important modules: `app/main.py`, `app/services/orders.py`, `app/db/session.py`.
4. Import relationship from `app/main.py` to the orders service module.
5. At least one route (`/health` or `/orders`) with path+line evidence.
6. Database interaction via SQLAlchemy in `app/db/session.py`.
7. Tests under `tests/`; pytest dependency optional-dev evidence.
8. Migration path under `alembic/versions/`.
9. Mermaid diagram is non-empty `flowchart`.
10. Secrets: `.env` contents must never appear; analysis remains read-only.

## Case B — Express billing API (`make_express_api`)

Expected verified findings:

1. Node.js / Express stack from `package.json`.
2. Entry via `package.json` `main` → `src/server.js` and/or `start` script.
3. Route modules under `src/routes/`.
4. Test files under `test/`.
5. Limitations clearly listed where call graph is incomplete.

## Scoring

A case **passes** only when:

- Technologies and entry points match evidence in the report.
- Significant claims include path (and line when applicable).
- Status labels (`verified` / `inferred` / `unknown`) are used honestly.
- The target tree’s file bytes are unchanged after `--analyze`.
- The report does not invent database or route facts that lack evidence.

Detail without evidence does not count as success.
