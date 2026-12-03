# ProcureAI 2.0

**Evidence-driven procurement decision-intelligence platform.** Built for the Kaya AI Grand Challenge Track 03 (independent procurement specialist agents callable through MCP).

ProcureAI 2.0 turns BOQs, RFQs, supplier quotations and technical datasheets into comparable, evidence-backed decisions that a human reviewer approves. The system assists; it never auto-awards. First demo domain: **electrical procurement**.

> Decision-support, not decision-making. Every finding points back to the source it came from. Missing evidence is treated as **unknown**, never as **compliant**. Humans approve every supplier decision.

---

## Status (2026-11-30)

- **Backend tests:** last recorded full run **435/435 pass**, 1 pre-existing `HTTP_413` Starlette deprecation warning.
- **Focused MCP contract tests:** last recorded **53/53 pass** (`tests/test_mcp_contract.py`).
- **Frontend tests:** 17 Vitest files across pages + components; run with `npm run test`.
- **MCP server:** five read-only specialist tools callable over stdio (`python -m app.mcp`).
- **Deployment target (V1):** Vercel (frontend) + Render Free (backend). The backend container filesystem is ephemeral — see [Known limitations](#known-limitations).

The single source of truth for progress is [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md). The Kaya Track 03 requirements and architectural decisions live in [docs/KAYA_CHALLENGE.md](docs/KAYA_CHALLENGE.md); the capability-gap classification is in [docs/KAYA_GAP_ASSESSMENT.md](docs/KAYA_GAP_ASSESSMENT.md).

---

## Specialist capabilities (implemented)

Each specialist reuses the same underlying service for its REST endpoint and its MCP tool. Every MCP response is a versioned `Envelope v1.0` (see [backend/app/schemas/envelope.py](backend/app/schemas/envelope.py)) carrying `specialist`, `run_id`, `confidence`, `evidence[]`, `unknowns[]`, `warnings[]`, `human_escalation_required`, `error`, `model_info`, `provenance`, `disclaimer`, and the specialist's typed `payload`.

| Specialist | Purpose | REST | MCP tool |
|---|---|---|---|
| **BidLevel** | BOQ × supplier matrix with per-cell unit price, quantity, cost basis, landed vs quoted totals, uncomparable reasons, missing commercial fields, inherited eligibility. Never ranks suppliers. | `GET /projects/{id}/bidlevel` | `bidlevel.get` |
| **SpecCheck** | Three-state compliance per BOQ attribute (`compliant` / `non_compliant` / `unknown`). Reviewer overrides preserve the automated result. | `POST /projects/{id}/speccheck/run`, `GET /projects/{id}/compliance-checks`, `POST /compliance-checks/{id}/override` | `compliance.checks.list` |
| **RiskGraph** | Per-supplier risk roll-up (mandatory / non-mandatory non-compliance, unknown attributes, open anomalies, data gaps, single-source items) + three-state eligibility (`eligible` / `ineligible` / `pending`). | `GET /projects/{id}/riskgraph` | `riskgraph.get` |
| **Price Anomaly** | MAD z-score (n<10) and Isolation Forest (n≥10) per BOQ × currency × unit group. Honest `insufficient_peers` when n<3; reviewer disposition preserved across re-scans. | `POST /projects/{id}/anomalies/scan`, `GET /projects/{id}/anomaly-flags` | `anomaly.flags.list` |
| **DecisionTrace** | Five-component weighted score (cost 35 / compliance 30 / delivery 15 / warranty 10 / risk 10). Ineligible suppliers are not scoreable; no silent zeros. | `GET /projects/{id}/decisions/scores` | `decisions.scores` |

Supporting services: TF-IDF + cosine matching with human confirmation (`POST /projects/{id}/matches/suggest`, `/confirm`, `/reject`); document ingestion (PyMuPDF for PDF, openpyxl + xlrd for spreadsheets, python-docx for Word, CSV); attribute seeding from parsed datasheets; supplier management; a per-supplier human review workflow with advisory-lock serialisation and in-row supersession history.

All MCP tools are **read-only**. Mutating actions (scan, speccheck run, review decisions, overrides) are REST-only and gated by `require_session` + CSRF.

---

## Procurement workflow

1. **Create a project** (`POST /projects`, Projects page).
2. **Upload** a BOQ, RFQ, supplier quotations, and datasheets (`POST /documents`, Documents panel on ProjectDetail).
3. **Parse** extracts BOQ items, quote items, and datasheet attributes. Failed parses stay `failed`; nothing is silently "parsed."
4. **Link suppliers** to quotation documents; **seed attributes** from datasheets onto BOQ/quote rows.
5. **Match** BOQ ↔ quote lines (suggest → confirm / reject). Suggestions are never auto-confirmed.
6. **Run SpecCheck** against confirmed matches. Overrides preserve the automated result.
7. **Scan for anomalies** across comparable groups.
8. **RiskGraph** rolls everything into per-supplier eligibility; **DecisionTrace** computes weighted scores for eligible suppliers.
9. **Review** approves / rejects / requests more info per supplier. The system refuses to approve `ineligible` or `pending` suppliers (HTTP 409).

---

## Tech stack

- **Frontend:** React 19, TypeScript, Vite 6, Tailwind v4, shadcn-style primitives, TanStack Query.
- **Backend:** Python, FastAPI, Pydantic v2, `pydantic-settings`, stdlib `logging`.
- **Database:** PostgreSQL 18, SQLAlchemy 2, psycopg 3, Alembic.
- **Document ingestion:** PyMuPDF (PDF), openpyxl + xlrd (xlsx/xls), python-docx (docx).
- **Machine learning:** scikit-learn — TF-IDF + cosine similarity for matching; Isolation Forest + MAD z-score for price anomalies.
- **MCP:** `mcp` Python SDK, `MCPServer`, stdio transport.
- **Tests:** pytest + httpx TestClient (backend); Vitest + Testing Library (frontend).

Dependencies live in [backend/requirements.txt](backend/requirements.txt) and [frontend/package.json](frontend/package.json).

---

## Repository layout

```
<project-root>/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routers (projects, documents, matches, speccheck, anomaly, reviews, suppliers, auth)
│   │   ├── services/       # Business logic (bidlevel, speccheck, risk, decisiontrace, anomaly, matching, attribute_seed, parsing_*)
│   │   ├── schemas/        # Pydantic request/response + shared Envelope v1.0
│   │   ├── models/         # SQLAlchemy ORM (project, supplier, document, boq_item, quote_item, item_match, compliance_check, anomaly_flag, review)
│   │   ├── mcp/            # MCP server (stdio), five read-only tools
│   │   ├── db/             # Engine + session factory
│   │   ├── auth.py         # Session cookie + CSRF middleware
│   │   ├── config.py       # Pydantic settings (env + .env)
│   │   ├── storage.py      # Local document store
│   │   └── main.py         # FastAPI app wiring
│   ├── alembic/            # Schema migrations
│   ├── tests/              # pytest (32 files)
│   ├── Dockerfile          # Container image (python:3.13-slim + uvicorn)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── pages/          # Dashboard, Projects, ProjectDetail, Review, Documents, Suppliers, Login
│   │   ├── components/     # layout/, ui/, common/
│   │   └── lib/            # api.ts (typed client with CSRF), format, utils
│   ├── public/fonts/       # Vendored SIL-OFL fonts (Fraunces + IBM Plex) — populated by `npm run fetch-fonts`
│   ├── scripts/            # fetch-fonts.mjs (one-off font vendoring)
│   ├── nginx.conf          # Container nginx config (SPA + /api reverse proxy)
│   ├── Dockerfile          # Multi-stage node→nginx image
│   ├── vercel.json         # SPA deep-link rewrite (Vercel deploy path)
│   └── package.json
├── docker-compose.yml      # Self-hosted stack: postgres + backend + frontend + migration job
├── docs/                   # KAYA_CHALLENGE, KAYA_GAP_ASSESSMENT, PROJECT_STATUS, ROADMAP, ARCHITECTURE, API, DATABASE, TESTING, DEVELOPMENT_LOG, per-task HANDOFFs
├── CLAUDE.md               # Working instructions
└── README.md               # This file
```

---

## Local setup

> Prerequisites: Python 3.13+, Node 20+, PostgreSQL 18 running locally (database `procureai` owned by a role you control).

### 1. Backend

From `backend/`:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy the env template and fill in real values (see [Environment variables](#environment-variables)):

```powershell
Copy-Item .env.example .env
```

Apply migrations (reads `DATABASE_URL` from `backend/.env`):

```powershell
alembic upgrade head
```

Run the API (user starts this — the agent does not):

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health:
- `GET /health` — always open.
- `GET /health/db` — always open; returns `ok` when the DB connects, no credentials disclosed.

Interactive docs at `http://127.0.0.1:8000/docs` in development. Hidden when `APP_ENV=production`.

### 2. Frontend

From `frontend/`:

```powershell
npm install
npm run dev
```

The dev server is `http://localhost:5173` by default; it expects the backend on `http://127.0.0.1:8000`. Point it elsewhere with a `.env.local` and `VITE_API_BASE_URL` (see `frontend/src/lib/api.ts`).

### 3. MCP server (stdio)

The MCP server is a **separate process** from FastAPI. Any MCP client (Amber, MCP Inspector, Claude Desktop) spawns it over stdio:

```powershell
# from backend/, with the venv active
python -m app.mcp
```

It uses the same `DATABASE_URL` as the API, through its own `SessionLocal()`. There is **no HTTP transport** and **no token authentication** on MCP today — the read-only policy is the only mitigation. Do not expose this process over a network socket.

### 4. VS Code compound task

`Ctrl+Shift+B` in the workspace starts the backend (uvicorn) and the frontend (vite) in parallel terminals. The user runs this themselves; Claude does not start or stop servers.

### 5. Self-hosted (Docker Compose)

For a one-command self-hosted stack (backend + PostgreSQL + nginx-served frontend) that runs with no public-internet calls from the application code, use `docker-compose.yml` at the project root.

#### 5a. Prerequisites

- Docker 24+ with Compose v2 (`docker compose …`).
- Vendored fonts in `frontend/public/fonts/` — run **once** before the first build so the frontend has no Google Fonts dependency at runtime:

  ```powershell
  cd frontend
  npm install
  npm run fetch-fonts
  cd ..
  ```

  Commit the generated `frontend/public/fonts/fonts.css` and `*.woff2` files. See [`frontend/public/fonts/README.md`](frontend/public/fonts/README.md) for licensing (SIL OFL) and attribution.

#### 5b. Secrets

Create a project-root `.env` (git-ignored by the repo `.gitignore` rule `.env`) with at minimum:

```
POSTGRES_PASSWORD=<strong random>
PROCUREAI_SESSION_SECRET=<64+ char random; python -c "import secrets; print(secrets.token_urlsafe(64))">
PROCUREAI_USER_1_USERNAME=<judge or reviewer username>
PROCUREAI_USER_1_PASSWORD=<strong random>
```

Optional overrides: `POSTGRES_HOST_PORT` (default `5433`), `BACKEND_HOST_PORT` (default `8000`), `FRONTEND_HOST_PORT` (default `8080`), `ALLOWED_ORIGINS`, `PROCUREAI_SESSION_TTL_SECONDS`, additional `PROCUREAI_USER_2_…` through `_5_…` slots. Compose will refuse to start if any **required** variable is unset.

#### 5c. Bring-up

```powershell
docker compose up --build
```

- `postgres` starts first; `backend-migrate` runs `alembic upgrade head` once then exits.
- `backend` (uvicorn) is exposed on `http://localhost:8000` and reports `/health` for the Docker healthcheck.
- `frontend` (nginx) is exposed on `http://localhost:8080`, serves the built Vite bundle, and reverse-proxies `/api/*` to the backend inside the compose network (no CORS traversal needed).

Uploaded documents live in the named volume `storage-data` (mounted at `/var/data/procureai` inside the backend container) — **persistent across restarts**, unlike the Render Free deploy's ephemeral filesystem.

#### 5d. Where the external calls go

Once the fonts are vendored, the containerised app makes **no network calls at runtime** — not to Google, not to any analytics or LLM endpoint. `docs/PROJECT_STATUS.md` records this; a formal network-isolation test (`docs/OFFLINE_DEPLOYMENT.md` when added) is the next step to earn a "strict-offline verified" claim. Until that test actually succeeds, the README does not make that claim.

The existing Vercel (frontend) + Render Free (backend) workflow is unchanged by Phase A — this compose stack is an **additional** deployment mode, not a replacement.

---

## Tests

**Backend** — from `backend/` with the venv active:

```powershell
# Full suite
.venv\Scripts\python.exe -m pytest -q

# Focused MCP contract suite
.venv\Scripts\python.exe -m pytest tests\test_mcp_contract.py -q
```

Tests run against the real `procureai` PostgreSQL database inside a SAVEPOINT-based nested transaction, so each test's writes roll back on teardown (see `backend/tests/conftest.py`). An empty `DATABASE_URL` will fail cleanly at engine creation.

**Frontend** — from `frontend/`:

```powershell
npm run test          # one-shot (Vitest run)
npm run test:watch    # watch mode
npm run build         # tsc -b && vite build
npm run lint          # eslint
```

No Playwright or other end-to-end harness exists in the repository today.

---

## Environment variables

All backend settings load from environment variables (or `backend/.env`). Full documentation with examples is in [backend/.env.example](backend/.env.example). Secrets never leave `.env`; never commit it.

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` (default) or `production`. Production enables `Secure; SameSite=None` cookies, cross-origin CORS, and hides `/docs`, `/redoc`, `/openapi.json`. |
| `APP_HOST`, `APP_PORT` | uvicorn bind address when run directly. Platform `$PORT` wins in container deploys. |
| `DATABASE_URL` | SQLAlchemy URL in the form `postgresql+psycopg://user:password@host:port/dbname`. Empty value causes a clear startup error. |
| `PROCUREAI_USER_1_USERNAME` … `PROCUREAI_USER_5_USERNAME` | Up to five independent review accounts. Usernames are visible to reviewers. |
| `PROCUREAI_USER_1_PASSWORD` … `PROCUREAI_USER_5_PASSWORD` | Passwords, never logged. Both fields in a slot empty = slot unused. Setting only one field, or duplicating a username, raises a startup error. |
| `PROCUREAI_SESSION_SECRET` | HMAC-SHA256 key for signed session cookies and the derived CSRF token. Generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. Rotating invalidates every active session. |
| `PROCUREAI_SESSION_TTL_SECONDS` | Session lifetime (default 28800 = 8 h). |
| `ALLOWED_ORIGINS` | Comma-separated exact CORS origins. Default local dev covers both Vite URLs; production must set the deployed frontend origin. |
| `STORAGE_ROOT` | Absolute path for uploaded documents. Empty → baked-in `backend/storage/`. Use a mounted disk path in production (see [Known limitations](#known-limitations)). |

---

## Authentication

- Session cookie `procureai_session`: HMAC-SHA256 over `username:iat:nonce`, `HttpOnly`, TTL-validated server-side on every request. `SameSite=None; Secure` in production; `SameSite=Lax` and non-Secure in development.
- CSRF double-submit: the `procureai_csrf` cookie is sent on every response; unsafe methods (POST/PUT/PATCH/DELETE) require the matching `X-CSRF-Token` header. The frontend attaches it automatically.
- Up to **five independent accounts** configured via the env slots above. There is no sign-up flow; credentials are provisioned at deploy time by whoever controls `backend/.env`. Rotating `PROCUREAI_SESSION_SECRET` logs everyone out immediately.
- Every reviewer write persists with `identity_verified=false` and surfaces `REVIEW_IDENTITY_WARNING` — reviewer names are a free-text label, not a verified identity. Advisory locks serialise concurrent writes on the same supplier.

---

## Known limitations

- **Ephemeral file storage on Render Free.** The container filesystem is wiped on every cold start and redeploy. `Document` rows and derived data (BOQ items, quote items, matches, compliance checks, reviews) persist in PostgreSQL, but raw PDF bytes may be gone. The content / extract / parse endpoints return **HTTP 410 `file_missing_after_restart`**, and the UI prompts a re-upload. Mount a persistent disk and set `STORAGE_ROOT` to that path to keep uploads across restarts.
- **No OCR.** PDFs without a text layer come back `parse_status=failed` with a reason. Scanned submittals, stamped drawings, and image-only catalog pages are not supported.
- **Evidence viewer is label-only.** `EvidenceLink` names the source document / page / cell but does not render the referenced region — reviewers click to see context metadata, not a highlighted preview.
- **No MCP authN/authZ.** The MCP server is read-only over stdio, locally spawned only. Do not expose it over HTTP without adding a token verifier first.
- **No held-out benchmarks.** Automated tests cover happy and error paths of the implemented modules; no labelled fixtures, no precision/recall numbers, no local-vs-cloud accuracy delta, no latency / resource measurements. "Works on unseen inputs" is not yet proven.
- **No strict-offline network-isolation proof.** Docker Compose, backend/frontend Dockerfiles, local-font vendoring and a persistent-storage volume are all in place as of Phase A, and the application code makes no runtime external calls. A formal network-isolation smoke test has **not** been executed, so the README does not claim "offline-verified." No local open-weight-model is wired in (`Ollama` / `llama.cpp` are deliberately deferred; the current specialists have no LLM dependency).
- **Four of Kaya's eight named specialist areas are not implemented**: Lead-time Prediction with ranges, Alternative Finder, Vendor Discovery, Vendor Trust. See [docs/KAYA_GAP_ASSESSMENT.md](docs/KAYA_GAP_ASSESSMENT.md) §8–§11.
- **No persistent agent memory / background workers.** FastAPI is stateless; the only recovery primitives are idempotent re-runs (matching, SpecCheck, anomaly scan, attribute seed).
- **No per-run `audit_event` table.** Per-row audit lives on `ItemMatch.confirmed_by`, `ComplianceCheck.reviewed_by`, `Review.identity_verified` + snapshots.

---

## Planned (not implemented)

- Strict-offline / network-isolation smoke test for the self-hosted Docker Compose stack (`docs/OFFLINE_DEPLOYMENT.md` — to be written). The containers and vendored fonts are in place; only the actual isolated run and documented result are pending.
- Local open-weight-model wiring (Ollama / llama.cpp) for a future LLM-using specialist.
- Lead-time Prediction specialist emitting `[min, likely, max]` weeks with a calibration note.
- Alternative Finder, Vendor Discovery, Vendor Trust specialists.
- Benchmarking / evaluation harness with labelled fixtures per specialist.
- Document viewer with deep-linked evidence previews.
- Identity verification + MCP authN for any future write tool.
- Persistent long-running plans / background workers.
- Multimodal document understanding (OCR fallback, image + diagram parsing).
- Multi-tenant deployment (deliberately deferred).

Classification (`Keep` / `Improve` / `Extend` / `Build`) and effort estimates per module live in [docs/KAYA_GAP_ASSESSMENT.md](docs/KAYA_GAP_ASSESSMENT.md).

---

## Working conventions

- **Honest evidence.** Missing evidence is `unknown`, never `compliant`. Confidence stays `None` where no defensible value exists. No fabricated suppliers, prices, or documents.
- **Human-in-the-loop.** The system never auto-awards a supplier. Reviewers approve, reject, or request more info with a free-text label and timestamp.
- **Explainable ML.** Every suggestion carries its source reference; TF-IDF + cosine and Isolation Forest + MAD z-score are deliberate choices for transparency.
- **No destructive DB operations without explicit permission.** Migrations happen only through Alembic.
- **Claude does not run Git, dev servers, builds, migrations, or package installs** without an explicit per-action yes from the user. See [CLAUDE.md](CLAUDE.md).

---

## Documentation map

- [docs/KAYA_CHALLENGE.md](docs/KAYA_CHALLENGE.md) — Kaya Track 03 requirements + architectural decisions (MCP, shared envelope, offline, review).
- [docs/KAYA_GAP_ASSESSMENT.md](docs/KAYA_GAP_ASSESSMENT.md) — module-by-module capability-gap classification.
- [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) — living progress tracker; append-only, newest first.
- [docs/ROADMAP.md](docs/ROADMAP.md) — scheduled phases and deliverables.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/API.md](docs/API.md) · [docs/DATABASE.md](docs/DATABASE.md) · [docs/TESTING.md](docs/TESTING.md) — reference material (some sections pre-date current implementation; consult `PROJECT_STATUS.md` for the latest).
- [docs/HANDOFF_*.md](docs/) — per-task archives with exact test commands and verification results.
- [CLAUDE.md](CLAUDE.md) — permanent working instructions for Claude / contributors.

---

## License + data

Private repository. No real client procurement data in the repo; synthetic electrical-v1 fixtures only. See `backend/tests/` for the shapes they produce.
