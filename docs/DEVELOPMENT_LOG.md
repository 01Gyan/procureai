# Development Log

A running record of project status, completed work, pending work and the next recommended task.
Most recent entry first.

---

## 2026-11-21 — Editorial-industrial design system (Phase A + B)

### Status
🟢 **Design tokens, typography, and essential editorial primitives in place.** Light theme is
the default; dark is first-class. Fonts load from Google Fonts (Fraunces + IBM Plex Sans + IBM
Plex Mono). No application screens were rewritten — existing layouts inherit the new look via
shadcn-compatible alias tokens. No packages installed, no servers started, no Git actions.

### Completed
- **Tokens and typography** (`src/index.css`): replaced the slate/teal palette with the
  editorial-industrial system — paper (`--surface-paper/panel/sunk`), ink (`--ink-900/600/400`),
  hairline `--rule`, burnt-copper `--accent` (#B35A1E light / #D97A3A dark), flag palette
  (`ok` moss / `review` ochre / `risk` oxblood / `unknown` neutral — equal to `--ink-400`).
  Shadcn aliases (`--color-background`, `--color-primary`, …) map to the editorial tokens so
  existing components inherit the look.
- Added `color-scheme: light dark`, tabular lining numerics, 2px copper focus ring,
  `prefers-reduced-motion` respect, and a print stylesheet forcing black-on-white with 16 mm
  A4 margins and hidden chrome for Dashboard / BidLevel / SpecCheck / RiskGraph /
  DecisionTrace.
- **Fonts** loaded via `<link>` in `frontend/index.html`: Fraunces (opsz 9–144, wght 400/500/600),
  IBM Plex Mono (400/500), IBM Plex Sans (400/500/600). No npm package added.
- **Restyled 5 existing components (unchanged public APIs)**:
  - `components/ui/button.tsx` — flat 2px radius; copper `default` reserved for genuinely
    primary human actions (confirm match / approve supplier); `secondary`, `outline`,
    `ghost`, `destructive`, `link` for everything else.
  - `components/ui/card.tsx` — restyled to a Panel aesthetic (hairline border, no shadow);
    `CardTitle` now renders as a micro-caps section label.
  - `components/common/EmptyState.tsx` — editorial note: serif italic title, sans caption,
    top hairline rule; no icon.
  - `components/common/MetricCard.tsx` — editorial Figure entry: top rule, micro-caps label,
    Plex Mono numeric, caption; `—` / "No data yet" when honestly unknown.
  - `components/common/HealthIndicator.tsx` — industrial `StatusMark` + Plex Mono micro-caps
    status (`BACKEND · OK · DEVELOPMENT` / `BACKEND · UNREACHABLE` / `BACKEND · CHECKING`).
- **Added 10 editorial primitives** under `components/ui/`:
  - `panel.tsx` — `Panel`, `PanelHeader`, `PanelBody`, `PanelFooter`
  - `page-header.tsx` — `PageHeader` with kicker + display + standfirst + meta/actions
  - `figure.tsx` — `Figure`, `FigureRow`
  - `status-pill.tsx` — `StatusPill` (`ok` / `review` / `risk` / `unknown` / `neutral`)
  - `evidence-link.tsx` — `EvidenceLink` (copper underline → source document)
  - `rule.tsx` — `Rule` with optional micro-caps section label
  - `breadcrumb.tsx` — `Breadcrumb` micro-caps path
  - `status-mark.tsx` — generic `StatusMark` + tone label
  - `key-number.tsx` — `KeyNumber` large Plex Mono headline numeric
  - `definition-list.tsx` — `DefinitionList` spec-sheet rows
- **Accessibility**: charcoal on ivory 13:1 (AAA); `--ink-600` on paper 7.1:1 (AAA);
  `--ink-400` darkened to 5.1:1 so captions still pass AA at 12 px; copper on paper 4.7:1
  for 14 px (AA); dark-mode copper lightened to maintain AA on bitumen.
- **Documentation**: updated `frontend/README.md` to describe the design system, token
  groups, typography scale, dark mode, print stylesheet, and the 10 new primitives.

### Files changed
- Modified (7): `frontend/index.html`, `frontend/src/index.css`,
  `frontend/src/components/ui/button.tsx`, `frontend/src/components/ui/card.tsx`,
  `frontend/src/components/common/EmptyState.tsx`,
  `frontend/src/components/common/MetricCard.tsx`,
  `frontend/src/components/common/HealthIndicator.tsx`,
  `frontend/README.md`, `docs/DEVELOPMENT_LOG.md` (this entry).
- Added (10): `frontend/src/components/ui/panel.tsx`, `page-header.tsx`, `figure.tsx`,
  `status-pill.tsx`, `evidence-link.tsx`, `rule.tsx`, `breadcrumb.tsx`,
  `status-mark.tsx`, `key-number.tsx`, `definition-list.tsx`.
- **Not touched** (deliberate — user asked to preserve screens): `App.tsx`, `main.tsx`,
  `routes.tsx`, `pages/*`, `components/layout/*`, `lib/*`, tests, `vite.config.ts`,
  `tsconfig*.json`, `eslint.config.js`, `components.json`, backend, `.vscode/`.

### Checks run
- **None.** Per the user-manages-runtime rule, I did not run `npm install`, `npm run dev`,
  `npm run test`, `npm run build`, `npm run lint`, or any server. Files were authored and
  reviewed statically. Existing `EmptyState.test.tsx` and `MetricCard.test.tsx` continue to
  assert on text content only, so the restyles should keep them passing — but the user
  verifies.

### Not implemented in this phase (deferred to Phase C–F per ROADMAP.md)
- Chrome rewrite (`AppShell`, `Sidebar`, `Topbar`) to the editorial masthead layout.
- Dashboard rewrite to "The brief".
- Module page stubs (`BidLevel`, `SpecCheck`, `RiskGraph`, `DecisionTrace`).
- `DataTable` primitive (lands with BidLevel on 26 Nov).

### Next recommended task
Continue on the 22 Nov ROADMAP row — Backend APIs (`POST /projects`, `GET /projects`,
`POST /suppliers`, `POST /documents`). Design work resumes on 23 Nov with Phase C (chrome)
and D (Dashboard rewrite) once the new endpoints give the shell real data to show.

---

## 2026-11-21 — PostgreSQL wired in: SQLAlchemy + Alembic + initial schema

### Status
🟢 **Database online, ORM + migrations configured, initial schema ready to apply.**
`procureai` exists on local PostgreSQL 18.4. Credentials live in `backend/.env` only;
never shown in chat, never committed. Dependencies are **not installed yet** — user will
run `pip install -r requirements.txt` and `alembic upgrade head` themselves.

### Completed
- Verified connection configuration: read `backend/.env`, parsed `DATABASE_URL`, displayed
  only a masked summary (password redacted). Confirmed `postgresql+psycopg://` scheme (psycopg
  3 driver).
- Created the `procureai` database via `psql`, using `PGPASSWORD` env var so the password
  never appears on a command line or in logs. Did not touch any existing database.
- Added SQLAlchemy wiring:
  - `backend/app/db/base.py` — `Base = DeclarativeBase`.
  - `backend/app/db/session.py` — lazy `get_engine()`, `_session_factory()`, `SessionLocal()`,
    FastAPI dependency `get_db()`. `pool_pre_ping=True`.
  - `backend/app/db/__init__.py` — re-exports.
- Added models (match `docs/DATABASE.md`):
  - `backend/app/models/mixins.py` — `TimestampMixin` (timezone-aware `created_at` /
    `updated_at`, server-side `now()` defaults).
  - `backend/app/models/project.py` — `Project` + `ProjectStatus` enum.
  - `backend/app/models/document.py` — `Document` + `DocumentType` / `DocumentParseStatus`
    enums; FK to `project` with `ON DELETE CASCADE`; indexed `project_id`.
  - `backend/app/models/supplier.py` — `Supplier` with unique name.
  - `backend/app/models/__init__.py` — registers every model with `Base.metadata`.
- Added Alembic:
  - `backend/alembic.ini` — no credentials; `sqlalchemy.url` set dynamically by env.py.
  - `backend/alembic/env.py` — imports `app.config.get_settings()` and `app.models`, pulls
    URL from `backend/.env`, enables `compare_type` and `compare_server_default`.
  - `backend/alembic/script.py.mako` — standard migration template.
  - `backend/alembic/README.md` — commands, conventions, destructive-op warning.
  - `backend/alembic/versions/20261121_0001_initial_schema.py` — creates `project`,
    `supplier`, `document` with FK + index. `downgrade()` drops them (flagged destructive).
- Updated `backend/app/config.py` to anchor `.env` lookup to `backend/` via an absolute path,
  so Alembic finds it no matter where it's invoked from.
- Updated `.env.example` to show the `postgresql+psycopg://` scheme (placeholders only).
- Added to `backend/requirements.txt`: `sqlalchemy>=2.0,<3.0`, `alembic>=1.13,<2.0`,
  `psycopg[binary]>=3.1,<4.0`.
- Updated `docs/DATABASE.md` to mark `project`, `supplier`, `document` as ✅ implemented and
  the other six entities as ⏳ still proposed.

### Files changed
- Added: `backend/app/db/{__init__,base,session}.py`,
  `backend/app/models/{__init__,mixins,project,document,supplier}.py`,
  `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`,
  `backend/alembic/README.md`,
  `backend/alembic/versions/20261121_0001_initial_schema.py`.
- Modified: `backend/requirements.txt`, `backend/app/config.py`, `.env.example`,
  `docs/DATABASE.md`, `docs/DEVELOPMENT_LOG.md` (this entry).
- Not touched: application code (frontend, `backend/app/main.py`), Git state, any existing
  database or data.

### Checks run
- `python -m py_compile` on all 11 new/modified Python files → **OK** (all compile).
- `psql` sanity queries via the bootstrap helper → server reachable, `procureai` created,
  trivial `SELECT current_database(), current_user` succeeded.
- **No pip install, no alembic upgrade, no pytest, no server start** — those are yours.

### Still only plans (not implemented)
- `boq_item`, `quote_item`, `item_match`, `anomaly_flag`, `compliance_check`, `review` —
  future migrations, one per feature that needs them.
- No API endpoint reads or writes the DB yet (health endpoint is unchanged).
- No seed data, no CRUD helpers, no document-upload flow.

### Next recommended task
Install the new deps and apply the migration (commands below), then start the
`POST /documents` upload endpoint that writes a `document` row with
`parse_status='pending'`.

---

## 2026-11-21 — Frontend foundation scaffolded + VS Code tasks

### Status
🟡 **Foundation stage, both sides scaffolded.** Backend skeleton unchanged (health endpoint
working). Frontend has a complete React + TypeScript + Vite + Tailwind v4 scaffold with a
dashboard shell. **No code has been run** this turn — no `npm install`, no builds, no servers.

### Completed
- Wrote the full frontend scaffold under `frontend/`:
  - Config: `package.json`, `tsconfig*.json`, `vite.config.ts` (React + Tailwind v4 + Vitest),
    `eslint.config.js`, `.prettierrc.json`, `components.json`, `.gitignore`, `.env.example`,
    `index.html`.
  - Entry: `src/main.tsx` (React Router + TanStack Query providers), `src/App.tsx`,
    `src/routes.tsx`, `src/index.css` (Tailwind v4 `@theme` tokens + dark-mode overrides),
    `src/vite-env.d.ts`.
  - Lib: `src/lib/utils.ts` (`cn`), `src/lib/api.ts` (typed fetch wrapper + `getHealth`).
  - UI primitives (hand-written shadcn style): `components/ui/button.tsx`,
    `components/ui/card.tsx`.
  - Layout: `components/layout/AppShell.tsx`, `Sidebar.tsx`, `Topbar.tsx` (dark-mode toggle,
    `HealthIndicator` chip).
  - Common: `components/common/EmptyState.tsx`, `MetricCard.tsx` (honest "—" / "No data yet"),
    `HealthIndicator.tsx` (TanStack Query, 15 s polling).
  - Pages: `pages/Dashboard.tsx`, `Projects.tsx` (shared "Not implemented yet" stub),
    `NotFound.tsx`.
  - Tests + setup: `src/test/setup.ts`, `EmptyState.test.tsx`, `MetricCard.test.tsx`.
  - `frontend/README.md` with setup / run / test instructions.
- Added `.vscode/tasks.json`:
  - `backend: dev (uvicorn)` — runs `${workspaceFolder}/backend/.venv/Scripts/python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000` with `cwd = ${workspaceFolder}/backend`.
  - `frontend: dev (vite)` — runs `npm run dev` (via `npm.cmd` on Windows) with
    `cwd = ${workspaceFolder}/frontend`.
  - `procureai: start dev (frontend + backend)` — compound, `dependsOrder: parallel`,
    `group: build` with `isDefault: true` so **Ctrl+Shift+B** triggers it.
  - Each dev task has its own dedicated terminal panel in a `procureai-dev` split group.
- Docs updated: `README.md`, `docs/ARCHITECTURE.md` (frontend now partially implemented),
  `docs/TESTING.md` (frontend commands added).
- Context7 consulted for Tailwind v4 + Vite setup to use current `@tailwindcss/vite` plugin
  and `@import "tailwindcss";` syntax instead of deprecated v3 directives.

### Files changed
- Added: ~25 files under `frontend/` and `.vscode/tasks.json`.
- Modified: `README.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`,
  `docs/DEVELOPMENT_LOG.md` (this entry). `CLAUDE.md` still carries the previous turn's
  uncommitted "user manages runtime" edit.
- Not deleted: `frontend/.gitkeep` left in place pending your approval (CLAUDE.md rule: don't
  delete without asking).

### Checks run
- **None.** Per the "user manages runtime" rule, I did not run `npm install`, `npm run dev`,
  `npm run build`, `npm run test`, uvicorn, pytest or any build/test command this turn. The
  code has been authored and reviewed for correctness statically but has not been executed.

### Still only plans (not implemented)
- Document ingestion, item matching, anomaly detection, compliance checks — no code.
- Database — no schema, no connection.
- Frontend pages for Projects / Documents / Suppliers / Review — currently a shared "Not
  implemented yet" stub.
- Playwright end-to-end tests — not scaffolded.

### Next recommended task
After you run `npm install` in `frontend/` and verify the compound task starts both servers:
start the first real backend+frontend feature pair — **`POST /documents` upload endpoint**
plus a minimal `/documents` upload UI. The dashboard's "Documents uploaded" metric will then
have a real value to render.

---

## 2026-11-21 — Pushed to private GitHub + tightened permanent instructions

### Status
🟢 **Scaffold is on GitHub.** `origin` remote is configured to the private GitHub repository,
and the user reports a successful push of `main`. Working tree clean.

### Completed
- Configured git remote `origin` → private GitHub repo.
- Pushed branch `main` (commits `6df69f3`, `1f80da0`) to GitHub (per user confirmation).
- Reviewed `CLAUDE.md`, `README.md`, `docs/DEVELOPMENT_LOG.md`; identified gaps vs. permanent
  policies (Context7 usage, tests-before-completion, secrets with a live remote).
- Updated `CLAUDE.md` to enforce: minimal scanning, reuse over duplication, Context7 for
  library docs, running tests before reporting completion, accurate README, no unnecessary
  installs, no secrets committed (incl. `git diff --cached` pre-commit check).
- Added a one-line "Repository: private GitHub" note to `README.md`.

### Files changed
- Modified: `CLAUDE.md`, `README.md`, `docs/DEVELOPMENT_LOG.md` (this entry).
- No application code touched. No packages installed.

### Checks run
- `git status` → clean before the edits.
- `git remote -v` → `origin` points to the private GitHub repo.
- No automated tests were run (documentation-only change).

### Still only plans (not implemented)
- Everything under `frontend/`, document ingestion, database, matching, anomaly detection,
  compliance checks, review workflow — unchanged from previous entry.

### Next recommended task
Start the first real backend feature: **`POST /documents` upload endpoint** that accepts a
file, saves it to a git-ignored `storage/` directory, and returns a stub record with
`parse_status = "pending"`. Database integration to follow.

---

## 2026-11-21 — First git commit of the scaffold

### Status
🟢 **Foundation committed to git.** Branch `master`, root commit `6df69f3`
(`chore: initial project scaffold`), 25 files, 960 insertions. Working tree clean.

### Completed
- Minor edit in `README.md`: folder-tree diagram now uses `<project-root>/` instead of a
  hard-coded `procureAI/` top-level name, and a note states the project does not depend on
  the folder being named `procureAI`.
- Verified nothing folder-name-specific is referenced in code or configuration.
- Staged all 25 scaffolding files; confirmed `.venv/`, `__pycache__/`, `.pytest_cache/` and
  `.env` are excluded by `.gitignore`.
- Made the initial commit on branch `master`.

### Files changed
- Modified: `README.md` (folder-tree diagram and note).
- New git state: root commit `6df69f3` containing the entire scaffold.

### Checks run
- `git status` after commit → **clean** (nothing to commit, working tree clean).
- `git log --oneline` → 1 commit on master.

### Next recommended task
Start the first real feature. A sensible first step is a **`POST /documents` upload endpoint**
that accepts an uploaded file, saves it to a local `storage/` directory (git-ignored) and
records a parse-stub (`parse_status = "pending"`) in memory for now — database integration to
follow once we commit to Supabase/Postgres.

---

## 2026-11-21 — Backend dependencies installed and verified

### Status
🟢 **Backend skeleton is runnable.** `backend/.venv/` created (Python 3.13.7), dependencies
installed from `requirements.txt`, `pytest` passes (1/1), and the dev server responds on
`GET /health`. Still no business logic, no database, no ML, no frontend.

### Completed
- Created virtual environment at `backend/.venv/` using the system `python` (3.13.7).
- Upgraded `pip` and installed `backend/requirements.txt` — FastAPI 0.165, Uvicorn 0.54,
  Pydantic 2.14, pydantic-settings 2.16, pytest 8.4, httpx 0.28, plus transitive deps.
- Ran `pytest` from `backend/`: **1 passed, 1 warning** (a Starlette/httpx deprecation warning
  suggesting `httpx2`; harmless for now).
- Started Uvicorn on `127.0.0.1:8765` and confirmed `GET /health` returned
  `{"status":"ok","app_env":"development"}`; `GET /docs` returned HTTP 200.
- Updated `README.md`, `docs/TESTING.md` (added a "Working commands" section) and
  `CHANGELOG.md`.

### Files changed
- Added: `backend/.venv/` (ignored by `.gitignore`), pytest cache (ignored).
- Modified: `README.md`, `docs/TESTING.md`, `CHANGELOG.md`, `docs/DEVELOPMENT_LOG.md`.

### Checks run
- `python -m pytest` → **1 passed, 1 warning** (httpx/starlette deprecation).
- `GET /health` via live Uvicorn → **200 OK**, body `{"status":"ok","app_env":"development"}`.
- `GET /docs` via live Uvicorn → **200 OK**.

### Still only plans (not implemented)
- Document ingestion, item matching, anomaly detection, compliance checks — no code.
- Database (no schema, no connection), frontend (not created), all ML under `ml/`.
- Nothing has been committed to git yet.

### Next recommended task
**Make the first git commit of the foundation**, then pick the first real feature. A sensible
first feature is a **document upload endpoint**: `POST /documents` that accepts an uploaded
file, stores it on local disk (temporary) and records a parse-stub with `parse_status =
"pending"`. Keep the database out of it for now — add that once we commit to Supabase/Postgres.

---

## 2026-11-21 — Git init + backend FastAPI skeleton

### Status
🟡 **Backend skeleton stage.** Git is initialized and a minimal FastAPI app exists with an
implemented `GET /health` endpoint and environment-based config. **No business logic, no
database, no ML, no frontend.** Backend dependencies are **not installed**, so no checks have
been run yet.

### Completed
- Ran `git init` (repository is now under version control; nothing committed yet).
- Scaffolded the backend:
  - `backend/app/__init__.py`, `backend/app/config.py` (Pydantic `Settings` from env / `.env`),
    `backend/app/main.py` (FastAPI app + `GET /health` returning `{status, app_env}`).
  - `backend/tests/test_health.py` (TestClient check for `/health`).
  - `backend/requirements.txt` (fastapi, uvicorn, pydantic, pydantic-settings, pytest, httpx).
  - `backend/pyproject.toml` (pytest config: `pythonpath`, `testpaths`).
  - `backend/README.md` (setup / run / test instructions).
  - Removed the now-unneeded `backend/.gitkeep`.
- Updated docs to match: `README.md`, `docs/API.md` (marks `/health` implemented),
  `docs/TESTING.md`, `CHANGELOG.md`.

### Files changed
- Added: `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/main.py`,
  `backend/tests/test_health.py`, `backend/requirements.txt`, `backend/pyproject.toml`,
  `backend/README.md`.
- Modified: `README.md`, `docs/API.md`, `docs/TESTING.md`, `CHANGELOG.md`.
- Removed: `backend/.gitkeep`.

### Checks run
- **None.** Dependencies are not installed, so `pytest` / the dev server have not been run.
  This is pending your approval to install packages.

### Still only plans (not implemented)
- Document ingestion, item matching, anomaly detection, compliance checks — no code.
- Database (no schema, no connection), frontend (not created), all ML under `ml/`.

### Next recommended task
**Install backend dependencies and verify the skeleton runs.** With your approval:
1. Create a virtual environment in `backend/` and `pip install -r requirements.txt`.
2. Run `pytest` (expect the `/health` test to pass) and start the dev server to confirm
   `GET /health` responds.
Then proceed to the first real feature (e.g. document upload endpoint) — one step at a time.

---

## 2026-11-21 — Project foundation set up

### Status
🟡 **Foundation stage.** Repository scaffolding and documentation are in place. **No application
code, database connection or ML model exists.** All features remain planned.

### Completed
- Inspected the (empty, non-git) project directory once.
- Created folder structure: `frontend/`, `backend/`, `ml/matching/`, `ml/anomaly_detection/`,
  `ml/evaluation/`, `tests/`, `docs/`, `.claude/rules/`, `.claude/skills/`, `.claude/agents/`
  (empty component folders kept via `.gitkeep`).
- Wrote documentation:
  - `README.md` — project overview, principles, planned features, planned stack, structure,
    setup status, roadmap.
  - `CHANGELOG.md` — records that project setup has begun.
  - `docs/ARCHITECTURE.md` — planned architecture, decisions marked **[NOT IMPLEMENTED]**.
  - `docs/DATABASE.md` — proposed entities and relationships, marked **proposed**.
  - `docs/API.md` — proposed API areas, marked **proposed**.
  - `docs/TESTING.md` — testing strategy, planned vs. working commands.
  - `docs/DEVELOPMENT_LOG.md` — this file.
- Wrote `CLAUDE.md` with permanent working instructions.
- Wrote `.gitignore` (Python, Node, Vite, venvs, IDE, generated files, secrets; `.env` and
  `.env.*` ignored but `.env.example` allowed) and a `.env.example` template.

### Files changed
- Added: `README.md`, `CHANGELOG.md`, `CLAUDE.md`, `.gitignore`, `.env.example`,
  `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/API.md`, `docs/TESTING.md`,
  `docs/DEVELOPMENT_LOG.md`, and `.gitkeep` placeholders in component folders.

### Checks run
- Verified the folder tree was created as intended (directory listing).
- No build, lint or test checks — there is no code to check yet, and no tooling is installed.

### Still only plans (not implemented)
- Everything in `frontend/`, `backend/` and `ml/` — no code.
- The database (no schema, no connection) — see `docs/DATABASE.md`.
- The API (no FastAPI app or endpoints) — see `docs/API.md`.
- All tests — no runnable test commands yet (see `docs/TESTING.md`).

### Next recommended task
**Initialize version control and the backend skeleton (with approval before installing
anything).** Concretely:
1. Run `git init` so Git status/history is available (the repo is currently not under Git).
2. Scaffold a minimal FastAPI backend with a single `GET /health` endpoint and a Pydantic
   settings module that reads configuration from environment variables — **no business logic**.
3. Set up a Python virtual environment and record dependencies, **only after confirming which
   packages to install.**

Do not start building the frontend or backend features until this foundation step is approved.
