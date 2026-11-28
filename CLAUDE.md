# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Inventory management web app for Botaniks, a small matcha manufacturer. Tracks raw materials, production batches, recipes, and shipments. Runs in production on Render (PostgreSQL/Supabase) and locally on SQLite. Flask + Gunicorn backend, server-rendered Jinja templates, no frontend framework.

## Commands

```bash
# Setup
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run locally (SQLite — leave DATABASE_URL blank in .env). Serves on :8000
python app.py

# Production server (also how the Dockerfile/Procfile launch it)
gunicorn app:app --bind 0.0.0.0:8000 --workers 2

# Tests — pytest suite in test_scripts/. Runs against an isolated throwaway SQLite DB
# (SQLITE_PATH temp file, built per session, wiped per test) — never touches data/inventory.db.
python -m pytest test_scripts -q
# With coverage:
python -m pytest test_scripts --cov=services --cov=routes --cov-report=term-missing

# One-time setup: enable the local pre-push pipeline (pytest + app-boot smoke test).
# Render auto-deploys on push with no gate in between, so this blocks `git push` locally
# if the suite or the smoke test fails — catching breakage before it reaches prod, not
# just after (the tests.yml GitHub Actions workflow is async and doesn't block deploy).
git config core.hooksPath hooks
```

Required env vars (`.env` locally): `SECRET_KEY`, `AUTH_USERNAME`, `AUTH_PASSWORD`, and `DATABASE_URL` (blank → SQLite at `data/inventory.db`; set → PostgreSQL). The app refuses to start without `SECRET_KEY` (raises) or auth vars (asserts in [auth.py](auth.py)).

## Architecture

Three layers, kept deliberately separate:

- **[app.py](app.py)** — all web page routes, form parsing, input validation, auth decorators, and the redirect flows between pages. ~3500 lines; this is where HTTP request handling lives. Also defines Jinja display filters (`fmt_num`, `dash`, `humanize`, `fmt_date`) and rate limiting.
- **[services/](services/)** — all business logic and DB operations, split by domain: `materials.py`, `lots.py`, `recipes.py`, `batches.py`, `shipments.py`, `audit.py`, `setup.py`. Routes call into these; services never import Flask.
- **[routes/api.py](routes/api.py)** — a Flask Blueprint (`/api/...`) returning JSON, used by the autocomplete/lot-selection JavaScript ([static/js/autocomplete.js](static/js/autocomplete.js)). Registered in app.py.

### Database abstraction — read this before writing any query

[database.py](database.py) makes SQLite and PostgreSQL interchangeable with **zero per-environment code changes**. Always go through it:

- Use `get_db_connection()` to get a `DatabaseConnection` wrapper (not the raw `get_connection()`).
- Write all SQL with `%s` placeholders. Call `db.execute(cursor, sql, params)` — it rewrites `%s` to `?` for SQLite automatically.
- Get insert IDs with `db.get_last_insert_id(cursor)` (handles `LASTVAL()` vs `lastrowid`).
- `db.close()` returns PostgreSQL connections to a module-level pool (kept warm for the process); for SQLite it closes the file handle. Don't bypass it.

### Schema and the lot-number model

Schema for fresh SQLite DBs is created by `create_database()` in [services/setup.py](services/setup.py); fresh **PostgreSQL** deploys use [init_db.py](init_db.py) instead. `create_database()` also does additive SQLite migrations (PRAGMA-checked `ALTER TABLE`) for existing local DBs — follow that pattern when adding columns.

Core tables: `raw_materials`, `raw_material_lots`, `recipes` + `recipe_materials`, `batches` + `batch_materials`, `shipments`, `audit_log`. Material stock is tracked per-**lot** in `raw_material_lots` (each receipt is a lot with its own quantity/expiry/cost); a material's available stock is the SUM over its active lots, not a single column. Batch creation deducts from specific lots (FIFO by received_date, or user-selected via the lot-selection UI) and records each deduction in `batch_materials`.

### Batch types (in [services/batches.py](services/batches.py))

- `standard` — deducts material lots immediately on creation.
- `mix` — an intermediate house-made product; creates/updates a pseudo-material in `raw_materials` with `is_housemade=True` so finished batches can consume it.
- `finished` with a `planned_completion_date` — **defers** material deduction; the batch sits in `Planned` status until promoted (when overdue, if stock suffices) into `Ready`, otherwise records a `promotion_failure_reason`. Deductions roll back atomically on insufficient stock.

Every mutating action calls `log_action(...)` ([services/audit.py](services/audit.py)) to write the audit log.

## Conventions

- Validation lives in the route (app.py): parse/strip form fields, validate, then render `error.html` with `back_link*` kwargs on bad input. Keep services free of HTTP concerns.
- User-facing messages after a redirect use Flask `flash()` (session-backed), not URL query params.
- Don't surface raw exception text to users — log it server-side and show a generic message (see the `create_batch` ValueError handling for the pattern).
- Excel exports go through `export_to_excel()` in [helper_functions.py](helper_functions.py) and land in `exports/`.
- **Writing code:** whenever you write, edit, fix, refactor or review code, follow [.claude/skills/ponytail-coding/SKILL.md](.claude/skills/ponytail-coding/SKILL.md). It runs `ponytail:ponytail`, picks lite/full/ultra for the task, and opens with a `ponytail: <level> — <why>` line. Re-check the level when the task changes, and announce each switch.

## Tests

`test_scripts/` is a pytest suite (`conftest.py` + `test_*.py`), one file per domain
(units, materials, lots, recipes, batches, shipments, audit, contacts) plus `test_routes.py` for HTTP/API
integration through the Flask test client and `test_list_sort_search.py` for list-page search and sort. `conftest.py` sets the env vars the app needs at
import, points the DB at an isolated temp SQLite file via `SQLITE_PATH`, builds the schema
once per session, and wipes every table between tests. Factory fixtures (`make_material`,
`make_lot`, `make_recipe`) seed data through the services layer; the `client`/`auth` fixtures
give an authenticated test client with CSRF + rate limiting disabled. Quantities in tests are
in base units (grams for mass) since that's how the services store them.

**Known gap:** tests run on SQLite; production is PostgreSQL. The suite verifies app logic, not
Postgres-specific behavior (Decimal return types, `LASTVAL()`, the connection pool).
CI ([.github/workflows/tests.yml](.github/workflows/tests.yml)) runs the suite on push and PR, but
it doesn't block Render's deploy. The pre-push hook is the real gate.

## Data safety & deploys

- **Pushing to `main` deploys to production** (Render auto-deploys, no gate in between).
- **Pushing on Windows:** the pre-push hook calls bare `python`, so put the venv on PATH first
  (`$env:PATH = "$PWD\.venv\Scripts;$env:PATH"` in PowerShell). Don't edit the hook.
- **Never connect to or write to the production DB** without explicit approval. For demos and
  screenshots, use `data/demo_inventory.db` (`scripts/seed_demo_data.py`).
- **Schema changes go in two places:** `services/setup.py` (SQLite, with the PRAGMA-checked
  `ALTER TABLE` pattern) and `init_db.py` (Postgres). Production schema changes need explicit approval.
- `scripts/repair_*.py` are one-off production data fixes. Don't rerun or copy them.

## Git

- Work on a branch off `main`, then merge via PR.
- Commit prefixes: `feat(scope):`, `fix(scope):`, `chore(scope):` (scope = domain, e.g. `lots`, `shipments`).
- No `Co-Authored-By` trailer on commits or PRs.

## UI work

Before editing `templates/`, `static/css` or `static/js`, load [.claude/skills/ui-design/SKILL.md](.claude/skills/ui-design/SKILL.md).
It holds the design audit, the approved design system, the known gaps and the UI working norms.

## Analytics layer (`analytics/`, in progress)

Power BI reporting for the portfolio. See [analytics/README.md](analytics/README.md) for the model, measures and limitations.

- **Demo data only.** `analytics/seed_analytics_data.py` builds `data/analytics_demo.db` (~6 months of
  simulated operations). Never point the analytics scripts at `data/inventory.db` or production.
- `analytics/views.sql` holds the star-schema views (facts + dimensions). `analytics/export_views.py`
  runs them and writes CSVs to `analytics/data/` for Power BI.
- Read-only: nothing in `analytics/` writes to app tables. `analytics/` is excluded from the Docker image.

