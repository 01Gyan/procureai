# ProcureAI 2.0 — Roadmap

_Last updated: 2026-11-22 — added Kaya Grand Challenge alignment section._

## Kaya AI Grand Challenge alignment

The project's north star is the Kaya AI Grand Challenge. Requirements,
architectural decisions (MCP, shared output envelope, shared intelligence,
private/offline deployment) and the compliance-gap assessment template live
in **[docs/KAYA_CHALLENGE.md](KAYA_CHALLENGE.md)** — single source of truth.

**Next planning activity (not started):** run the Kaya Compliance and
Capability Gap Assessment per the template in `docs/KAYA_CHALLENGE.md §6`.
Classify every existing module (BidLevel, Matching, SpecCheck, RiskGraph,
DecisionTrace, Anomaly, Review) and every missing specialist (Lead-time
prediction, Alternative Finder, Vendor Discovery, Vendor Trust, MCP
interoperability, Offline deployment, Persistent execution, Multimodal
processing, Benchmarking) as **Keep / Improve / Extend / Build**, record
severity + evidence + dependencies + effort, and separate
hackathon-critical from post-hackathon items.

Do NOT begin implementation of the gap assessment, MCP server, or offline
deployment from this roadmap entry alone — a dedicated session is required.

## Deadline policy

- **30 November 2026** — Complete implementation, pre-deployment testing, security checks, and
  initial deployment.
- **1 – 5 December 2026** — Post-deployment testing and stabilization.

These dates are **fixed**. Scope flexes before the dates do; see "Priorities" below. Kaya
scope items that were not in the original roadmap must be triaged against the 30 Nov
deadline during the gap assessment; depth > breadth.

## Priorities

1. **A reliable end-to-end procurement workflow is the primary goal** — upload BOQ / RFQ /
   quotations / datasheets → parse → match → compare offers (BidLevel) → check specs
   (SpecCheck) → surface risks (RiskGraph) → human review and approval, with evidence at
   every step. Nothing ships without this working end to end.
2. **Optional features stay secondary** and only land after the core flow is reliable. See
   the "Optional / stretch" section at the bottom.
3. **Honest status.** A task is only marked ✅ when there is observable evidence (a committed
   file, an applied migration, a passing test, a working endpoint). Verified completed work
   is preserved verbatim; incomplete work is never ticked off because it was planned.
4. **CLAUDE.md principles hold throughout** — evidence-first UI, human-in-the-loop approval,
   no fabricated data, explainable ML, destructive DB ops only with explicit permission.

Status legend: ✅ done · 🟡 in progress · ⏳ not started · ⚠️ blocked

---

## Phase 1 — Build (21 – 29 Nov)

### 21 Nov — Database foundation ✅ done

**Deliverables**
- PostgreSQL 18 database `procureai` on localhost.
- SQLAlchemy 2 + psycopg 3 + Alembic wired into the backend.
- Initial schema: `project`, `supplier`, `document` (plus `alembic_version`), with FK
  `document.project_id → project.id ON DELETE CASCADE` and index `ix_document_project_id`.
- Session factory, lazy engine, and FastAPI `get_db` dependency under `backend/app/db/`.
- Declarative models + `TimestampMixin` + enums under `backend/app/models/`.

**Evidence (verified 2026-11-21)**
- `alembic current` → `20261121_0001 (head)`.
- `information_schema.tables` in `procureai.public` lists exactly: `alembic_version`,
  `document`, `project`, `supplier`. All initial row counts = 0.
- Installed in `backend/.venv/`: `sqlalchemy 2.1.9`, `alembic 1.20.1`, `psycopg 3.3.9`,
  `psycopg-binary 3.3.9`.
- Files on disk: `backend/app/db/{base,session,__init__}.py`,
  `backend/app/models/{project,document,supplier,mixins,__init__}.py`,
  `backend/alembic.ini`, `backend/alembic/env.py`,
  `backend/alembic/versions/20261121_0001_initial_schema.py`.
- Details: `docs/DEVELOPMENT_LOG.md` entry _"PostgreSQL wired in: SQLAlchemy + Alembic +
  initial schema"_.

**Also completed on 21 Nov (ahead of schedule, kept here so future work doesn't duplicate it)**
- Project scaffold (`README.md`, `CLAUDE.md`, `CHANGELOG.md`, `docs/*`, `.gitignore`,
  `.env.example`).
- Backend skeleton (FastAPI `GET /health` with Pydantic settings, pytest `test_health` passing).
- Frontend scaffold (React 19 + TS + Vite 6 + Tailwind v4 + shadcn-style primitives +
  dashboard shell with dark mode + live health indicator + 2 Vitest tests).
- VS Code workspace: `.vscode/{tasks,launch,settings,extensions}.json` — Ctrl+Shift+B
  launches backend + frontend in parallel.
- Git repo initialized, pushed to private `github.com/01Gyan/procureai` as `main` with
  Claude attribution removed from history.

**Honest gap**: a number of these files are **not committed yet** — the user handles Git
commits in VS Code. "Done" here means the code exists on disk and has been verified to work,
not that it is on the remote.

---

### 22 Nov — Backend APIs ⏳ not started

**Deliverables**
- `POST /projects`, `GET /projects`, `GET /projects/{id}` — minimum viable CRUD for the
  top-level entity, backed by the real SQLAlchemy session.
- `POST /suppliers`, `GET /suppliers`.
- `POST /documents` — multipart upload, writes a `document` row with
  `parse_status = 'pending'`, stores bytes under a git-ignored `backend/storage/`.
- Pydantic request/response schemas kept distinct from ORM models (clean API contract).
- Pytest coverage: at least one happy-path and one validation-error test per endpoint.

**Done when**
- Each endpoint returns the correct status code and payload against the real `procureai`
  DB; a new `project`, `supplier`, and `document` row round-trip through the API; `pytest`
  green.

---

### 23 Nov — Frontend and API integration ⏳ not started

**Deliverables**
- Replace the "Not implemented yet" stubs with real views:
  - `/projects` — list, create, open detail.
  - `/documents` — upload per project; status shown from backend, not fabricated.
  - `/suppliers` — list, create.
- Extend `frontend/src/lib/api.ts` with typed clients for the 22 Nov endpoints.
- Loading, empty, error and unknown states are all explicit — never silent.

**Done when**
- Round-trip in the browser: create a project → row exists in DB. Upload a document →
  file on disk, `document` row with real UUID, `parse_status = 'pending'`.

---

### 24 Nov — Document upload and extraction ⏳ not started

**Deliverables**
- Choose a PDF extractor (PyMuPDF vs pdfplumber) against a real datasheet sample —
  propose with reasons and get approval before installing.
- Spreadsheet extraction via pandas + openpyxl.
- Successful parse: move `document.parse_status` to `'parsed'` and persist extracted rows
  to a staging table (schema introduced here or 25 Nov, whichever fits the data).
- Failed parse: `parse_status = 'failed'` with a stored error reason. Never silently
  "parsed".

**Done when**
- A representative BOQ PDF and a representative Excel BOQ both yield parsed rows; failures
  are surfaced to the UI as `failed`, not hidden.

---

### 25 Nov — BOQ and supplier quotations ⏳ not started

**Deliverables**
- Alembic migration adding `boq_item` and `quote_item` (per `docs/DATABASE.md`).
- Endpoints: list / filter BOQ items per project; list / filter quote items per project
  and per supplier.
- Frontend tables carrying evidence columns (source document + page / row reference) —
  not just raw numbers.

**Done when**
- End-to-end: upload a BOQ → BOQ items appear with provenance. Upload a supplier
  quotation → quote items appear, linked to supplier, with provenance.

---

### 26 Nov — ML matching and BidLevel ⏳ not started

**Deliverables**
- `ml/matching/`: TF-IDF + cosine-similarity model to suggest BOQ ↔ quote-item links.
  **Suggestions only** — never auto-confirmed.
- `item_match` table + endpoints: `suggest`, `confirm`, `reject` (confirm/reject require
  a human action; stored with reviewer + timestamp).
- **BidLevel** view: side-by-side supplier comparison across matched BOQ lines. Every
  cell carries the source evidence (price, lead time, source document). Where a supplier
  didn't quote, the cell is explicitly **unknown**, not zero.

**Done when**
- On a labeled fixture, matching reports precision/recall; the UI shows a scored
  suggestion with its evidence; a human can confirm or reject each one.

---

### 27 Nov — SpecCheck and anomaly detection ⏳ not started

**Deliverables**
- `compliance_check` table + logic comparing quoted spec attributes against requirement /
  datasheet values. **Three outcomes only**: `compliant`, `non_compliant`, `unknown`.
  Missing data is always `unknown`.
- **SpecCheck** view: per-line compliance status with the evidence that led to it.
- `anomaly_flag` table + Isolation Forest price-anomaly scan under `ml/anomaly_detection/`.
  Flags are prompts for human review, not verdicts.

**Done when**
- On a test fixture with known non-compliances, SpecCheck surfaces them with evidence.
- On a test fixture with known price outliers, the anomaly scan flags them for review
  (with score + reason).

---

### 28 Nov — RiskGraph + DecisionTrace + human approval workflow ⏳ not started

> Negotiation Intelligence (module E) and Decision Simulator (module F) are **optional /
> stretch** — see the bottom of this file. They are not part of the 28 Nov deliverable.


**Deliverables**
- Risk aggregation per supplier: missing data, single-source items, price outliers,
  non-compliances, failed parses — rolled into a transparent per-supplier risk view.
- **RiskGraph** view: visual summary (network / matrix) linking risks to the evidence
  that created them. No risk is shown without a drill-down to its source.
- `review` table + human approval workflow. **Never** an auto-approve path.

**Done when**
- A reviewer can see every risk's provenance, override a flag with a note, and record an
  approval decision in `review`.

---

### 29 Nov — Integration and end-to-end testing ⏳ not started

**Deliverables**
- Playwright end-to-end covering: upload → parse → match → BidLevel → SpecCheck →
  RiskGraph → approve.
- Pytest coverage for API contracts and critical ML behaviours (match suggestion returns
  evidence; anomaly flag never auto-closes; compliance unknown-on-missing).
- Close any gaps the end-to-end tests expose. No new scope.

**Done when**
- Full-stack run (Ctrl+Shift+B) + Playwright suite + pytest suite + Vitest suite are all
  green locally.

---

## Phase 2 — Harden and deploy (30 Nov)

### 30 Nov — Security, pre-deployment verification, and initial deployment ⏳ not started

**Security review**
- Secrets scan across the repo (no `.env` committed, no hard-coded tokens / keys).
- Dependency audit: `pip-audit` for Python, `npm audit` for the frontend. Resolve highs
  and above before deploy.
- DB hardening: create a **dedicated non-superuser app role** with least-privilege grants
  (SELECT / INSERT / UPDATE / DELETE on the app's own tables only; no CREATE / DROP in
  production). `backend/.env` points at this role, not `postgres`.
- CORS review on FastAPI (allow only the deployed frontend origin).
- Error responses must not leak stack traces or credentials.
- HTTPS termination on the deployment target.

**Pre-deployment verification**
- Alembic migrations apply clean on an empty DB (drop & recreate a **scratch** DB — never
  the `procureai` one — to test).
- Backend starts under production settings; frontend `npm run build` has 0 errors.
- Full test suites (pytest + Vitest + Playwright) all green.

**Initial deployment**
- Target environment TBD — proposed with reasons and user approval before provisioning.
- Deploy with zero real supplier data.

**Done when**
- The deployment URL responds; `/health` is green; a smoke test (create project → upload
  document → see result) passes against the deployed stack.

---

## Phase 3 — Post-deployment stabilization (1 – 5 Dec)

### 1 Dec — Fresh-environment testing ⏳ not started
- Reproduce setup from a clean checkout on a clean machine (or a wiped scratch env), with
  a clean DB. Confirm the documented setup steps are sufficient — `pip install`,
  `npm install`, Alembic upgrade, Ctrl+Shift+B.
- Fix any documentation gaps found.

### 2 Dec — Functional testing ⏳ not started
- Exercise every documented workflow end-to-end with realistic sample inputs. Use
  anonymized real document formats; never fabricated supplier data presented as real.
- Catalogue defects (don't fix yet).

### 3 Dec — Security and reliability testing ⏳ not started
- Credential rotation drill (change DB password, confirm app picks it up from `.env`
  without code changes).
- Failure injection: DB down, parse failure, upload too large, malformed file, missing
  evidence. Verify the UI shows the real state, not a silent success.
- Error-response hygiene — no stack traces in responses.

### 4 Dec — Bug fixes and regression testing ⏳ not started
- Fix the defects catalogued on Dec 2 – 3.
- Re-run pytest + Vitest + Playwright. All green before closing.

### 5 Dec — Final verification and demo readiness ⏳ not started
- One clean run of the full workflow with a representative electrical procurement
  sample.
- Package demo narrative: inputs, system actions, evidence shown, human decisions taken.
- Document known limitations honestly in `README.md`.

---

## Optional / stretch items (secondary)

Not required for the 30 Nov deadline and not required for the 5 Dec sign-off. Picked up
only after the core flow (BidLevel · SpecCheck · RiskGraph · DecisionTrace · review +
approval) is reliable end-to-end:

- **Negotiation Intelligence** (module E) — supplier clarification questions, commercial
  gap highlights, draft negotiation suggestions for human review. Builds on BidLevel +
  SpecCheck.
- **Decision Simulator** (module F) — hypothetical discounts, freight/delivery
  variations, split-purchase scenarios. Builds on DecisionTrace's scoring engine.
- Supabase migration from local PostgreSQL.
- OAuth / multi-tenant access boundaries.
- Advanced ML beyond TF-IDF + Isolation Forest (embeddings-based matching, learned
  anomaly models).
- Dashboard analytics beyond "state of this project".
- Playwright + pytest + Vitest in a GitHub Actions CI pipeline.
- Notification / email system for pending reviews.
- Internationalization, exportable PDF audit trail, bulk re-run of matching.

---

## How this roadmap is maintained

- Status is updated **only** when evidence exists. Planning a task does not mark it done.
- Every status change here is paired with a dated entry in `docs/DEVELOPMENT_LOG.md`
  describing what shipped and what was verified.
- If a date slips, the task is moved (not deleted) and the slip is recorded here with the
  reason. The 30 Nov and 5 Dec deadlines don't move; scope does.
