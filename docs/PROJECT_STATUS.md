# ProcureAI 2.0 — Project Status

_Living document. Updated after every substantial task. Last update: 2026-11-22 (supplier-id linking on quote_item — 41/41 pytest passing)._

**This is the single mandatory progress-tracking file.** `README.md`, `CLAUDE.md`,
`CHANGELOG.md`, `docs/DEVELOPMENT_LOG.md` and `docs/ROADMAP.md` are updated only when a
change genuinely alters setup, rules, or the schedule — not routinely. Keep this file
concise; after each task, update only the sections that actually changed.

Legend: ✅ implemented + verified · 🟡 implemented, not yet verified · ⏳ not started · ⚠️ blocked

**Verification status** (used on every feature line below and in task reports):
- `implemented` — code written and syntax-checked, behaviour not exercised.
- `automated-tested` — covered by passing automated tests exercising the real code path.
- `manually-tested` — the user ran it and confirmed; the exact action is recorded.
- `independently-verified` — a separate check (UI round-trip, smoke test, audit) confirmed it.

A test is only reported as passed if it was actually executed this turn. Warnings,
failures and deferred cases are stated honestly; failing tests are never hidden or
silently removed.

Full overview and schedule live in [README.md](../README.md),
[docs/ARCHITECTURE.md](ARCHITECTURE.md), and [docs/ROADMAP.md](ROADMAP.md). This file is
status only — no duplication.

---

## 1 · Project overview and objectives

An **evidence-driven procurement decision-intelligence platform**. Turns BOQs, RFQs,
supplier quotations and datasheets into structured, comparable, evidence-backed decisions
reviewed by humans. First demo: electrical procurement.

Core modules (**core = mandatory for 30 Nov**): BidLevel · SpecCheck · Price Anomaly
Detection · RiskGraph · DecisionTrace · human review/approval.
Optional stretch: Negotiation Intelligence · Decision Simulator.

Non-negotiables: evidence-first UI · unknown ≠ compliant · no fabricated data · humans
approve every decision · explainable ML · `Decimal` for all money math.

## 2 · Confirmed completed work

### ✅ Implemented and verified by observable evidence
- **PostgreSQL 18 database** `procureai` exists on localhost; `alembic current` →
  `20261121_0001 (head)`; tables `project`, `supplier`, `document`, `alembic_version` all
  present; row counts 0. _(Verified 2026-11-21 via SQLAlchemy query.)_
- **Backend skeleton**: FastAPI `GET /health` returns `{"status":"ok","app_env":"development"}`;
  `pytest` 1 passed. _(Verified live before DB wiring; endpoint itself unchanged since.)_
- **`GET /health/db`** returns `{"status":"ok","database":"procureai"}` against the real
  DB; maps `SQLAlchemyError` → **HTTP 503**. _Verified by pytest._
- **`POST /projects` / `GET /projects` / `POST /suppliers` / `POST /documents`** — thin
  routers under `app/api/`, Pydantic schemas distinct from ORM under `app/schemas/`,
  `DocumentStore` (local disk, FastAPI-dependency-injectable) under `app/storage.py`.
  Multipart upload saves to `backend/storage/<uuid><ext>`, records metadata in
  `document` table with `parse_status='pending'`. Validation: extension allowlist (415),
  empty (400), >25 MB (413), bad enum (422), missing project (404), duplicate supplier
  name (409 via existing `uq_supplier_name`). _All verified by pytest._
- **`backend/storage/`** directory tracked via a self-ignore `.gitignore` — the folder
  is in Git but nothing uploaded will be.
- **New dep installed** (approved): `python-multipart 0.0.34` — required by FastAPI for
  `multipart/form-data`.
- **PyMuPDF 1.28.2 installed** (approved) and pinned `>=1.24,<2.0` in
  `backend/requirements.txt`. Use `import pymupdf`; the legacy `import fitz` still works
  but is deprecated upstream.
- **Supplier linking on parse-items** — **automated-tested** (5 tests):
  - `parsing.normalize_supplier_name()` — lowercase → strip parentheticals → tokenise
    alphanumerics → drop corporate-suffix tokens (`pvt`, `ltd`, `llc`, `limited`, `inc`,
    `corp`, `company`, `co`, `gmbh`, `ag`, `sa`, `plc`, `bv`, `nv`, plus `synthetic`
    for our dataset). Deterministic, no fuzzy matching, no ML.
  - `parsing._extract_supplier_name()` — content-anchored: locates the "QUOTATION REF"
    line on page 1, takes the topmost non-banner span above it. Banner recognised by
    the fixed marker `"PROCUREAI 2.0 DEVELOPMENT"`.
  - `ParseQuoteResult.supplier_name_raw` now carries the extracted name.
  - API-layer helper `_match_supplier_by_normalized_name(db, raw_name)` returns
    `(supplier_id, warning)`. Exactly one normalized match → `(id, None)`. No match →
    `(None, "no_matching_supplier:<raw>")`. More than one → `(None,
    "ambiguous_supplier_match:<n>_candidates_for:<raw>")`. **Never creates suppliers.**
  - `_persist_quote_items()` accepts the `supplier_id` and writes it on every row.
    Combined with the existing idempotent delete-and-insert, re-parsing preserves the
    link without duplicating rows.
  - Resolution happens in the API layer, not the pure parser, so `services/parsing.py`
    stays free of DB dependencies.

- **BOQ + Quote item parsing** (`POST /documents/{id}/parse-items`) — **automated-tested** (9 tests):
  - New service `app/services/parsing.py` uses PyMuPDF's `get_text("dict")` to recover
    positioned spans, groups them into rows by y-proximity, and assigns to columns by
    x-range (column x-ranges tuned to our synthetic dataset's layout).
  - New tables `boq_item` and `quote_item` (migration `20261121_0003`, applied) with
    `UNIQUE (source_document_id, line_no)` for duplicate prevention, FK CASCADE from
    project / document, FK SET NULL from supplier (future join).
  - BOQ fields captured: `item_code`, `description`, `specification`, `quantity`, `unit`.
  - Quote fields captured: `description`, `specification`, `quantity`, `unit`,
    `unit_price`, `currency`, `line_total` (derived: qty × unit_price in `Decimal`),
    `discount_pct`, `tax_pct` (from header), `lead_time_weeks`, `warranty_months`,
    `exclusions`, `quotation_ref` (from header).
  - Per-row `source_ref` JSONB stores `{page_no, line_no, raw_text}` for traceability.
  - Per-row `warnings` JSONB stores validation flags: `missing_quantity`,
    `non_numeric_quantity:<raw>`, `missing_unit`, `non_standard_unit:<unit>` (e.g.
    `coil`), `missing_price`, `non_numeric_price:<raw>`, `non_numeric_lead:<raw>`,
    `non_numeric_warranty:<raw>`, `missing_description`. Doc-level warnings:
    `missing_quotation_ref`, `missing_currency`, `no_items_extracted`.
  - Idempotent: a second call deletes the prior rows for that `source_document_id` and
    re-inserts (scoped delete; no other data touched).
  - Endpoint rejects documents in non-`parsed` state (409), datasheets (400), unknown IDs
    (404). Returns slim `ParseItemsResult` (document_id, type, items_count, warnings,
    quotation_ref, currency).
  - One-time scratchpad script also added `datasets/synthetic/electrical-v1/source/pdf/boq.pdf`
    so the parser has a BOQ PDF to work with.

- **PDF extraction** (`POST /documents/{id}/extract`) — **automated-tested** (10 tests):
  - Service `app/services/extraction.py` opens a PDF with PyMuPDF, returns per-page text
    (1-based `page_no`), raises `ExtractionError` with a short reason code for
    `file_not_found` / `unsupported_extension:*` / `open_failed:*` / `empty_pdf` /
    `page_read_failed:*` / `no_text_layer`.
  - Endpoint persists result to `document.extracted` (JSONB) and sets
    `parse_status='parsed'` or `'failed'`. Failed rows also record the reason + timestamp
    + extractor tag for later audit.
  - Original file bytes on disk are never touched (invariant covered by a dedicated test).
  - Alembic migration `20261121_0002` added nullable `JSONB` column; applied successfully
    to the live `procureai` DB (`alembic current` → `20261121_0002 (head)`).
  - Return shape is a slim `DocumentExtractResult` (id / parse_status / page_count /
    chars_extracted / extraction_error); pages live in JSONB, not in every response.
- **Synthetic electrical dataset v1** (`datasets/synthetic/electrical-v1/`): one fictional
  project, 15-line BOQ, three supplier quotations (Volteq / Northstar / Meridian), a
  per-item datasheet attribute JSON, and a labelled matching-evaluation set kept in a
  separate `evaluation/` folder. All files prominently labelled SYNTHETIC. Deliberate test
  cases baked in (see `datasets/synthetic/electrical-v1/README.md`): equivalent items with
  three different wordings, similar-but-different pole counts, unit mismatch (metres vs
  coil), quantity mismatch, missing tech spec (IP rating), missing commercial info
  (unquoted lines), high-price outlier (Volteq cable), low-price outlier with spec
  deviation (Meridian capacitor bank), delivery/warranty differences, multiple scope
  exclusions, IP65-vs-IP54 compliance gap. Nothing loaded into PostgreSQL yet.
- **Synthetic PDFs added** (`datasets/synthetic/electrical-v1/source/pdf/`): 3 quotation
  PDFs + 3 datasheet PDFs generated with PyMuPDF from the existing CSV/JSON (same values,
  so numbers and specs stay consistent across formats). Every page carries a
  "SYNTHETIC — NOT REAL PROCUREMENT DATA" banner. Text layer is extractable (round-trip
  checks passed for item names, outlier prices, exclusion clauses, IP54 compliance gap,
  deviation note and absent IP rating).

- **Frontend ↔ API integration (code written, awaiting live run)**:
  - `backend/app/main.py` — added `CORSMiddleware` for `http://(127.0.0.1|localhost):5173`.
  - `frontend/src/lib/api.ts` — extended with `Project`, `Supplier`, `Document` types +
    `listProjects`, `createProject`, `createSupplier`, `uploadDocument`. `ApiError` now
    extracts FastAPI `detail` (incl. 422 Pydantic arrays) for readable user messages.
  - `frontend/src/lib/format.ts` — shared date / short-id / status-to-pill / byte-size
    formatters, used by every page for consistency.
  - `frontend/src/pages/Projects.tsx` — real page: table + create form, TanStack Query
    with `useMutation` for create; loading / empty / error / success states explicit.
  - `frontend/src/pages/Suppliers.tsx` — create form + session-local list (no GET
    endpoint yet, so the UI says so honestly rather than inventing a list).
  - `frontend/src/pages/Documents.tsx` — project selector + type selector + file picker
    with client-side extension + size + empty guards (mirrors backend limits);
    multipart upload via `FormData`.
  - `frontend/src/pages/Review.tsx` — new editorial placeholder (28 Nov milestone).
  - `frontend/src/routes.tsx` — stubs replaced with the real pages (and `Review`).
  - `frontend/src/pages/Dashboard.tsx` — "Active projects" tile shows live count;
    Recent activity panel shows the five newest projects; three other tiles honestly
    stay at "—" / "No data yet" because the matching endpoints don't exist yet.
    Structure of the dashboard is unchanged.
- **Backend deps installed** in `backend/.venv/`: sqlalchemy 2.1.9, alembic 1.20.1,
  psycopg 3.3.9 + binary, fastapi, uvicorn, pydantic, pydantic-settings, pytest, httpx.
- **Git repository** initialised, `main` branch, pushed to private
  `github.com/01Gyan/procureai`; history cleaned of Claude attribution trailers.
  **Local-only commits exist for later work** (see §6).

### 🟡 Implemented, awaiting user verification (not run since authoring)
- **Backend ORM layer**: `app/db/` (base, session, lazy engine, `get_db` dependency);
  `app/models/` (`Project`, `Document`, `Supplier`, `TimestampMixin`, enums).
  Syntax-checked via `python -m py_compile`, not exercised by pytest or API.
- **Alembic**: `alembic/env.py` reads URL from `app.config`; initial migration applied
  to the DB (verified above) — downgrade path exists but **never run**.
- **Frontend scaffold**: React 19 + TS + Vite 6 + Tailwind v4 + shadcn-style primitives;
  dashboard shell, dark-mode toggle, `HealthIndicator` wired to `GET /health`.
  **`npm install` has never been run on this machine**; `npm run dev`, `npm run build`,
  `npm run test`, `npm run lint` have not been executed. Nothing in the frontend has been
  rendered or tested yet.
- **Editorial-industrial design system (Phase A + B)**: new tokens in `src/index.css`;
  Fraunces + IBM Plex Sans + IBM Plex Mono loaded via Google Fonts in `index.html`;
  10 new primitives added (`Panel`, `PageHeader`, `Figure`/`FigureRow`, `StatusPill`,
  `EvidenceLink`, `Rule`, `Breadcrumb`, `StatusMark`, `KeyNumber`, `DefinitionList`);
  5 existing components restyled with public APIs unchanged. **Not rendered yet.**
- **VS Code workspace**: `.vscode/tasks.json` compound build task; `launch.json` debug
  profiles; `settings.json`; `extensions.json`. Ctrl+Shift+B configured to run backend
  (uvicorn :8000) + frontend (vite :5173) in parallel. **Not exercised yet.**
- **Documentation set**: `README.md`, `CLAUDE.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`,
  `docs/DATABASE.md`, `docs/API.md`, `docs/TESTING.md`, `docs/DEVELOPMENT_LOG.md`,
  `docs/ROADMAP.md`. Accuracy verified against current state.

## 3 · Current development stage and task

- **Stage:** 24–25 Nov (ROADMAP Document ingestion + BOQ/quote item extraction) —
  structured BOQ and quotation rows now persisted to `boq_item` / `quote_item` tables
  (migration `20261121_0003`), parsed from the synthetic PDFs via positional analysis.
- **Current task:** none in flight.

## 4 · Next tasks (priority order)

1. **Verify the frontend works** — user runs `npm install` + `npm run dev`; confirm the
   restyled dashboard renders and `HealthIndicator` reaches `GET /health`. Optionally
   extend the top-bar chip to also reflect `GET /health/db`. Promotes 🟡 → ✅ or surfaces
   fixes.
2. **22 Nov — Backend APIs** (`POST /projects`, `GET /projects`, `POST /suppliers`,
   `POST /documents` with multipart upload + git-ignored `backend/storage/`). Pydantic
   schemas kept distinct from ORM; pytest per endpoint; add a pytest for `GET /health/db`.
3. **23 Nov — Frontend ↔ API integration** — replace "Not implemented yet" stubs with
   real Projects / Documents / Suppliers pages using the new editorial primitives.
4. **24 Nov — Document ingestion**: decide PyMuPDF vs pdfplumber against a real datasheet
   (propose before install); openpyxl for Excel; honest `parse_status`.

See [docs/ROADMAP.md](ROADMAP.md) for days 25 – 30 Nov and 1 – 5 Dec.

## 5 · Pending features and optional stretch

**Pending — core (must ship by 30 Nov):**
BOQ/quote item ingestion & tables · TF-IDF item matching (`item_match`) · **BidLevel**
comparison matrix · unit/spec normalisation with `Decimal` math · **SpecCheck**
(three-state with mandatory-attribute hard gates) · Isolation Forest anomaly flags ·
**RiskGraph** · **DecisionTrace** scoring (weights cost 35 / compliance 30 / delivery 15 /
warranty 10 / risk 10, configurable) · review + approval workflow · `audit_event`
append-only log · least-privilege DB role for prod · pluggable `DocumentStore` (local
→ object storage at deploy) · security review · initial deployment.

**Optional stretch (only after core is reliable):**
Negotiation Intelligence · Decision Simulator · Supabase migration · OAuth / multi-tenant ·
embeddings-based matching · GitHub Actions CI · notifications/email · i18n · exportable
PDF audit trail · bulk re-run of matching.

## 6 · Known bugs, blockers, unresolved decisions

**Unresolved decisions (all needed before the relevant day):**
- ~~**PDF extractor** — PyMuPDF vs pdfplumber.~~ **Decided 2026-11-21: PyMuPDF.**
  Installed and pinned. pdfplumber explicitly excluded.
- **Hosting target** — Fly.io / Render / Supabase+Vercel / VM. Decide by 28 Nov.
- **Object storage** — `DocumentStore` backend for prod (S3-compatible / Supabase Storage).
  Decide alongside hosting.
- **Prod DB role** — before 30 Nov, create a non-superuser role with least-privilege grants
  and update `backend/.env` away from `postgres`.

**Open items / hygiene:**
- Local commits for backend DB wiring, frontend scaffold, VS Code tasks, design system
  (Phase A + B), `docs/ROADMAP.md`, `docs/PROJECT_STATUS.md` are **uncommitted / unpushed**.
  User manages Git in VS Code.
- PostgreSQL password that was pasted in chat is **not yet rotated** (noted, user-managed).
- `backend/alembic/` downgrade path is destructive; only to be run with explicit permission.
- `backend/storage/` directory does not exist yet — will be added with 22 Nov's
  `POST /documents` endpoint; must be covered by `.gitignore`.

**No known bugs.** Nothing has been exercised end-to-end since the design-system changes.

## 7 · Tests actually performed and their results

| When | What | Result |
|---|---|---|
| 21 Nov | `pytest` in `backend/` after install | **1 passed, 1 warning** (`test_health_ok`). |
| 21 Nov | Live `GET /health` via uvicorn on :8765 | **HTTP 200**, body `{"status":"ok","app_env":"development"}`. |
| 21 Nov | `GET /docs` on uvicorn | **HTTP 200**. |
| 21 Nov | `python -m py_compile` on 11 new/modified backend .py files | **OK** (syntax clean). |
| 21 Nov | `alembic current` / `alembic upgrade head` / `alembic current` | before: empty; upgrade applied `20261121_0001`; after: `20261121_0001 (head)`. |
| 21 Nov | SQLAlchemy `SELECT table_name FROM information_schema.tables` | `alembic_version`, `document`, `project`, `supplier`; row counts all 0. |
| 21 Nov | Re-verify DB connectivity via app engine after design-system changes | Same four tables, counts all 0. No credentials in output. |
| 21 Nov | `python -m py_compile backend/app/main.py` after adding `GET /health/db` | **SYNTAX OK**. |
| 21 Nov | `pytest -v` (Task 2 suite, after `python-multipart` install) | **17 passed, 2 warnings, 1.07 s** — covers `/health`, `/health/db`, `POST /projects` (×5), `POST /suppliers` (×4), `POST /documents` (×6). All test writes rolled back via SAVEPOINT; real `procureai` DB untouched. Warnings: httpx/starlette TestClient deprecation (harmless); Starlette `HTTP_413_REQUEST_ENTITY_TOO_LARGE` → `HTTP_413_CONTENT_TOO_LARGE` rename (will update when SA rules Starlette-level). |
| 21 Nov | Task 3 — frontend ↔ API integration | **Code written, not exercised.** No frontend build / dev-server run / vitest run was performed (per user-managed-runtime rule). Backend pytest **not** re-run; `CORSMiddleware` addition is a middleware-only edit that doesn't change endpoint behaviour. |
| 21 Nov | Task 4 — PDF extraction, after `alembic upgrade head` → `20261121_0002 (head)` | **24 passed, 2 warnings, 1.17 s.** 7 extraction tests: Volteq quotation (supplier + outlier price + exclusion + 3P note), Meridian LED datasheet (missing-spec), Meridian capacitor datasheet (deviation), 404, unsupported-extension soft fail, corrupt-PDF soft fail, original-file-bytes invariant. Writes rolled back via SAVEPOINT. |
| 21 Nov | Task 4 — **verification** (`alembic current` → `20261121_0002 (head)`, then `pytest -v`) | **27 passed, 2 warnings, 1.24 s.** Added 3 tests: blank-page PDF → `no_text_layer` graceful fail; vector-only PDF → `no_text_layer` graceful fail; explicit `pending → parsed` transition with per-page `page_no` + `filename` / `storage_ref` preserved. **1 test initially failed** (`test_extract_empty_pdf_marks_failed`) because PyMuPDF refuses to save a 0-page PDF (`ValueError: cannot save with zero pages`); test was reshaped to use a 1-page blank PDF (same code path via the sibling `no_text_layer` guard). **No feature code changed.** |
| 21 Nov | Task 5 — BOQ + quote item parsing, after `alembic upgrade head` → `20261121_0003 (head)` | **36 passed, 2 warnings, 2.57 s.** 9 new parsing tests: BOQ → 15 rows with source_refs; Volteq quote → 15 rows with prices + discounts + lead/warranty + line_total + 18% tax header; Northstar quote → 14 rows with `non_standard_unit:coil` warning; Meridian quote → 14 rows with low-outlier 215 000 price + reactor exclusion captured; 409 on un-extracted; 400 on datasheet; 404 on unknown id; idempotent on repeat (unique constraint + delete-insert); warnings column is always a `list[str]`. All writes rolled back via SAVEPOINT. |
| 22 Nov | Task 5B — supplier linking (`pytest -v`) | **41 passed, 2 warnings, 2.47 s.** 5 new tests + 1 updated: supplier matched → every row carries the UUID; suffix-tolerant match (`"Volteq Switchgear"` ↔ `"Volteq Switchgear Pvt. Ltd. (SYNTHETIC)"`) works; unknown supplier → `supplier_id` NULL + `no_matching_supplier:<raw>` warning and the DB verifiably contains no auto-created row; ambiguous match (2 existing suppliers normalize to same key) → NULL + `ambiguous_supplier_match:2_candidates_for:<raw>`; repeated extraction keeps the link. **1 defect found during verification and fixed**: the first extractor filtered spans by y-position only, which picked the address instead of the letterhead — switched to content-anchored extraction (QUOTATION REF line + banner filter). Only the extractor helper changed; no schema change. |
| — | **Frontend `npm run test` / `npm run build` / `npm run dev`** | **Never executed on this machine.** |
| — | **Playwright end-to-end** | Not scaffolded. Planned 29 Nov. |

## 8 · Deployment deadline — 30 November 2026

Fixed. Scope flexes before the date does. Pre-deploy gate: Alembic applies clean on an
empty scratch DB, backend starts, frontend builds with 0 errors, pytest + Vitest green,
security review (secrets scan, `pip-audit`, `npm audit`, non-superuser DB role,
CORS lockdown, no stack traces leaked). See [docs/ROADMAP.md](ROADMAP.md) for the full
30 Nov deliverables list.

## 9 · Post-deployment testing — 1 – 5 December 2026

1 Dec fresh-environment test · 2 Dec functional · 3 Dec security + reliability ·
4 Dec bug fixes + regression · 5 Dec final verification + demo readiness.

---

### Task-close protocol

At the end of every substantial task, update **only the sections that changed** in this
file:

1. **Promote** items from 🟡 → ✅ (or add new ✅) with the evidence that confirmed them.
2. **Append** the current task to §7 with what was actually run.
3. **Update** §3 (current stage) and §4 (next tasks).
4. **Log** any new blocker or unresolved decision in §6.
5. End with a one-line "what was done · what to build next".

Do not re-read or refresh `README.md`, `CLAUDE.md`, `CHANGELOG.md`,
`docs/DEVELOPMENT_LOG.md` or `docs/ROADMAP.md` by default. Touch them only when a change
genuinely affects their content (setup commands, permanent rules, schedule shifts,
notable milestones) and say which one and why in the task report.
