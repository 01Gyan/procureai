# ProcureAI 2.0 — Project Status

_Living document. Updated after every substantial task. Last update: 2026-11-26 (Projects list Action column — Edit + Delete added; backend gains `PUT /projects/{id}` and `DELETE /projects/{id}` with a dependency-count guard that refuses hard delete when the project still has documents / items / matches / compliance checks / anomaly flags / reviews; CORS now allows PUT; frontend shows pre-populated Edit dialog and a named-confirmation Delete dialog with the 409 counts surfaced. Backend 270/0 (was 263, +7), frontend 86/86 (was 80, +6), `vite build` green 455 kB JS / 133 kB gz)._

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
- **SpecCheck — three-state attribute compliance** (`POST /projects/{id}/speccheck/run`,
  `GET /projects/{id}/compliance-checks`) — **automated-tested** (14 tests):
  - Non-destructive migration `20261122_0005` adds nullable `attributes` JSONB column
    to `boq_item` and `quote_item` with fixed envelope
    `{"attributes": {...}, "mandatory": [...]}`, and creates `compliance_check` table
    with `UNIQUE (item_match_id, attribute)`, FK CASCADE on project/boq/quote/match,
    CHECK on `result ∈ {compliant, non_compliant, unknown}`.
  - **`item_match_id` is NOT NULL** — PostgreSQL treats each NULL in a UNIQUE
    constraint as distinct, so a nullable FK there would admit duplicates. Design
    note persisted in the migration file.
  - Comparator `app/services/speccheck_rules.py`: **exact comparison by default**;
    numeric tolerances deliberately absent. The single active semantic rule is
    `ip_rating` (`IEC 60529`: higher IP covers lower). Each rule carries a
    `justification` string reviewed at code review.
  - Service `app/services/speccheck.py` reads matches and compares each key in
    `boq_item.attributes.attributes`; missing quote value → `unknown` (never silently
    `compliant`); missing BOQ attribute → no row written (no fabricated pass).
  - `mode='confirmed'` (default) uses only confirmed matches → `provisional=false`.
    `mode='all'` includes suggested matches and marks every row `provisional=true`.
    Rejected matches never produce rows.
  - Per-row evidence: `required_source_ref` (BOQ source + dataset anchor
    `boq_attributes.json`) and `quoted_source_ref` (quote source + dataset anchor
    `datasheets.json`). A reviewer can trace both sides.
  - `mandatory` flag mirrors the BOQ envelope list; **hard-eligibility gate semantics
    are enforced later by DecisionTrace, not here.**
  - Idempotent re-run: `UNIQUE (item_match_id, attribute)` plus the upsert code
    preserves `reviewed_by != NULL` rows untouched; everything else is refreshed.
  - Transaction-safe: service stages writes, endpoint commits atomically, rolls back
    on exception. Directly tested by injecting a comparator failure (0 rows survive).
  - New dataset artefact: `datasets/synthetic/electrical-v1/source/boq_attributes.json`
    — hand-authored required attributes for all 15 BOQ lines with `mandatory` lists.

- **Anomaly — price-outlier scanning** (`POST /projects/{id}/anomalies/scan`,
  `GET /projects/{id}/anomaly-flags`, `POST /anomalies/{id}/review`) —
  **automated-tested** (17 tests):
  - Non-destructive migration (same file) creates `anomaly_flag` with
    `UNIQUE (quote_item_id)`, FK CASCADE, CHECK on `method ∈ {mad, mad_zero,
    isolation_forest}` and `status ∈ {open, reviewed_ok, reviewed_issue}`.
  - Service `app/services/anomaly.py` groups by `boq_item_id` over confirmed
    matches (default), filters out `unit_mismatch` / `quantity_mismatch` rows,
    skips any group with mixed currency or unit (warning, never silently
    normalised), skips rows with `unit_price IS NULL` (warning).
  - **`n < 3` → `insufficient_peers:<boq_line>:n=N`** warning, no flag. Two-point
    comparisons are not statistical.
  - **`3 ≤ n < 10` → MAD z-score**: `0.6745 × (price − median) / MAD`, flag
    `|z| > 3.0`. **MAD = 0** (identical peers): differing rows get
    `method='mad_zero'`, `score NULL`, `reason={high,low}_outlier_vs_identical_peers`
    — honest signal, just not scoreable.
  - **`n ≥ 10` → `sklearn.ensemble.IsolationForest(contamination='auto',
    random_state=42)`**. Code-path covered by a unit test on 12 synthetic prices.
    **The current synthetic corpus (3 suppliers per line) never exercises the IF
    branch end-to-end.** Real validation waits for a multi-supplier corpus.
  - `mode='all'` optionally scans groups assembled from suggested matches; every
    flag then carries `provisional=True`.
  - Idempotent re-scan preserves `reviewed_ok` / `reviewed_issue` rows; only `open`
    rows refresh. Review captures `reviewer` + UTC timestamp + optional note.
  - Every response carries a disclaimer: *"Anomaly flags are prompts for human
    review. They are NOT evidence of fraud or overpricing."*

- **BOQ ↔ Quotation matching** (TF-IDF + cosine) — **automated-tested** (17 tests, including explicit rollback-on-failure):
  - Service `app/services/matching.py` using `sklearn.feature_extraction.text.TfidfVectorizer`
    (lowercase, English stopwords, unigrams + bigrams, alphanumeric 2+ char tokens) and
    `sklearn.metrics.pairwise.cosine_similarity`. Scores combined description +
    specification for each item.
  - Scores clamped to `[0, 1]` in `_clamp_score()`; DB `CHECK (similarity_score >= 0 AND
    similarity_score <= 1)` as defence-in-depth.
  - `ItemMatch.confidence_band` computed property: `high ≥ 0.6`, `medium ≥ 0.3`,
    `low < 0.3`. Exposed in `/matches` responses so low-confidence rows stay visibly
    distinct.
  - Every matching response carries a `disclaimer` field: *"Similarity measures text
    overlap only — it is NOT proof of technical compliance. SpecCheck and human review
    are required before any supplier decision."*
  - **Transaction-safe** `/suggest`: service stages inserts/updates on the session but
    never commits; endpoint wraps the call in `try / db.commit() / except … db.rollback()`
    so a mid-run failure leaves the DB untouched. **Directly verified** by
    `test_suggest_matches_rolls_back_on_mid_run_failure`: monkeypatches the service's
    internal `_clamp_score` to raise after the first few calls, confirms HTTP 500 +
    `detail="matching_failed"`, and asserts zero `item_match` rows remain for the project
    after `expire_all()`.
  - **Human decisions preserved on re-run**: `/suggest` upserts only rows in
    `status='suggested'`. `confirmed` / `rejected` rows are counted + left untouched;
    reported via `confirmed_preserved` / `rejected_preserved` in the response.
  - Mismatch flags on every row: `quantity_mismatch` (exact `Decimal` comparison, nulls
    → not a mismatch — unknown ≠ mismatch) and `unit_mismatch` (exact normalized-string
    comparison; **no unit conversion** — `metre` vs `coil` is honestly flagged).
  - New schema (migration `20261122_0004`, applied): `item_match` table with
    `UNIQUE (boq_item_id, quote_item_id)`, FK CASCADE on project / boq_item / quote_item,
    CHECK constraints on score range and status enum, indexes on project / boq / quote /
    status.
  - Endpoints:
    - `POST /projects/{id}/matches/suggest` — top-k ∈ [1, 10], default 3.
    - `POST /matches/{id}/confirm` and `POST /matches/{id}/reject` — take `reviewer` and
      optional `notes`; stamp `confirmed_at` / `rejected_at` (UTC).
    - `GET /projects/{id}/matches` — list sorted by `similarity_score desc`.
  - New dep (approved): `scikit-learn 1.9.1` pinned `>=1.5,<2.0` in `backend/requirements.txt`.
    Transitive: `numpy 2.5.5`, `scipy 1.18.1`, `joblib 1.6.0`, `threadpoolctl 3.8.0`.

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

### 🟡 Task 8 — RiskGraph + DecisionTrace + review workflow (code only; migration pending)

**Status: `implemented` across the board; one 5-test slice `automated-tested`; every other case requires migration `20261122_0006` to be applied first.**

Files written this task (not yet exercised end-to-end):
- Migration `backend/alembic/versions/20261122_0006_review.py` — adds `review` table (per-(project, supplier) decision with full snapshots and `superseded_snapshots` JSONB array) and nullable `override_result` + `override_reason` + CHECK on `compliance_check`. **Not applied yet** — user runs `alembic upgrade head`.
- Models: new `app/models/review.py` (`Review`, `ReviewDecision`); updated `app/models/compliance_check.py` with `override_result`, `override_reason`, and `effective_result` property.
- Schemas: new `app/schemas/review.py` with three-state `EligibilityStatus`, `ReviewCreate/Read/CreateResponse/ListResponse`, `ScoresResponse`, `RiskGraphResponse`, `ComplianceOverrideCreate/Response`, plus `REVIEW_IDENTITY_WARNING`.
- Services: new `app/services/risk.py` (per-supplier risk roll-up + three-state eligibility) and `app/services/decisiontrace.py` (five-component scoring 35/30/15/10/10, Decimal(6,2), max 100.00, landed-vs-partial cost-basis negotiation with same-currency gate).
- API: new `app/api/reviews.py` with `GET /projects/{id}/riskgraph`, `GET /projects/{id}/decisions/scores`, `GET /projects/{id}/reviews`, `POST /projects/{id}/suppliers/{supplier_id}/review`. Advisory `pg_advisory_xact_lock(hashtextextended(...))` serialises per (project, supplier); eligibility is recomputed inside the locked transaction; 409 on approving `ineligible` or `pending`; prior decisions move into `superseded_snapshots` with `supersedes_previous_decision: true` in the response.
- Compliance override: `POST /compliance-checks/{id}/override` in `app/api/speccheck.py` — writes only `override_result`, `override_reason`, `reviewed_by`, `reviewed_at`, `notes`; never mutates automated `result` or source refs. SpecCheck's `reviewed_by != NULL` preservation (Task 7) keeps the override across re-runs.
- `app/main.py` registers the new router.

**Issue K fix (2026-11-22, this task):** `app/services/risk.py` `_compute_eligibility` previously used a dict comprehension that silently discarded a second confirmed match on the same BOQ line. Replaced with a list-per-BOQ-line build; two or more confirmed matches now emit a `pending_reasons` entry `multiple_confirmed_matches_for_boq_line` carrying every `item_match_id`, and skip per-attribute evaluation so the gate never fires on ambiguous evidence. This forces a human to resolve which match is authoritative before approval. **Covered by 5 focused unit tests — see §7 row dated 22 Nov below.**

**Safeguards wired (per the plan):**
- **Identity**: `IDENTITY_VERIFIED = False` constant; every review row stores it; every response surfaces `REVIEW_IDENTITY_WARNING`; migration documents this as a shortcut until auth lands.
- **Race protection**: PostgreSQL advisory xact lock on `review:{project}:{supplier}` + `SELECT … FOR UPDATE` on the existing row + eligibility recomputed inside the lock.
- **Cost calculation**: `_line_landed_total` requires discount_pct + tax_pct + freight to ALL be present per line; otherwise the whole project drops to `cost_basis='partial_quoted_cost'`; cross-supplier currency mismatch → `cost_basis='uncomputable'`; response carries `cost_basis` + `cost_basis_detail` with explicit `uncomputable_reason` codes.
- **Review overwrite**: UNIQUE(project_id, supplier_id) + `superseded_snapshots` JSONB array; migration + model + ROADMAP all say this is NOT an append-only audit log — `audit_event` provides that in a later task.

**Known limitations (Task 8, documented, not fixed in this task):**
- The multi-match pending reason does not include which checks fired; a reviewer sees `item_match_ids` but must click through to find the underlying compliance findings.
- Frontend `pages/RiskGraph.tsx` and `pages/Review.tsx` are **not implemented in this task** — API-only delivery.

**Cleanup applied in this task (Issues 2–7 from the self-inspection report):**
- **Issue 2** — review POST decorator now carries `status_code=status.HTTP_201_CREATED`; handler drops to 200 only on supersede. OpenAPI docs now advertise the correct creation status.
- **Issue 3a** — override endpoint now assigns `row.notes = payload.notes` unconditionally; sending `notes: null` clears notes (was previously impossible). Covered by `test_override_create_accepts_null_notes_for_clearing`.
- **Issue 3b** — `backend/app/services/speccheck.py` preservation key changed from `existing.reviewed_by is not None` to `existing.override_result is not None`. An active override is still preserved on SpecCheck re-run; a **cleared** override (override_result IS NULL) now re-enters the else branch so automated columns refresh instead of staying frozen. Code comment records the rationale. No Task 7 regression — no Task 7 endpoint sets `ComplianceCheck.reviewed_by` (verified via `grep reviewed_by backend/tests` — only `test_anomaly.py` matches, and on `AnomalyFlag` not `ComplianceCheck`).
- **Issue 4** — `backend/app/api/reviews.py` dropped unused imports (`Body`, `Any`) and dead helpers (`_risks_as_dict`, `_scores_as_dict`).
- **Issue 5** — `backend/app/services/risk.py` dropped unused `matches_by_id` build and the unused `project_id` kwarg from `_supplier_risk_payload`; `backend/app/services/decisiontrace.py` dropped unused `AnomalyStatus` + `AnomalyFlag` imports, unused `flags` preloading, and unused `confirmed` / `flags_by_quote` kwargs on `_risk_component`.
- **Issue 6** — `_effective_result` free function removed from `risk.py`; all 5 call sites in `risk.py` and 1 in `decisiontrace.py` now use the existing `ComplianceCheck.effective_result` model property. Covered by three `test_effective_result_*` tests.
- **Issue 7** — dead `IDENTITY_VERIFIED = False` constant removed from `backend/app/api/speccheck.py`. `ComplianceOverrideResponse` schema gained an `identity_verified: bool = False` field for parity with review responses, and the endpoint stamps it on every reply (same stance as the `/review` endpoint). Covered by `test_override_response_defaults_identity_verified_false_and_carries_warning`.

**Post-review follow-ups applied (Issues I/II/III from the second self-inspection):**
- **Issue I** — `IDENTITY_VERIFIED` promoted to the single shared source in `backend/app/schemas/review.py`. Both `backend/app/api/reviews.py` and `backend/app/api/speccheck.py` now import from there, and `app.schemas.__init__` re-exports it. Covered by `test_identity_verified_is_shared_and_false` and `test_both_endpoints_reference_the_same_identity_constant`.
- **Issue II** — review POST decorator now carries `responses={200: {...}, 201: {...}}` so the OpenAPI schema advertises both the creation and supersede paths. Covered by `test_review_post_openapi_advertises_201_and_200` (reads `app.openapi()` and asserts both status codes point at `ReviewCreateResponse`).
- **Issue III** — override endpoint distinguishes "notes absent from body" (preserve) from "notes explicitly null" (clear) via Pydantic v2's `payload.model_fields_set`. Only when `"notes" in payload.model_fields_set` does the row's `notes` get reassigned. Covered by 5 tests exercising both constructor kwargs and JSON parsing, including absent-in-json vs explicit-null-in-json.

**What still needs user action to promote this to verified:**
1. ~~Apply migration~~ — done, head is `20261122_0006`.
2. ~~Full backend `pytest`~~ — done, **123 passed, 0 failed, 2 warnings, 13.16 s**.
3. ~~End-to-end integration of a review POST with real DB~~ — done, 14 new integration tests in `tests/test_task8_integration.py` exercise approval gate, rejection path, supersession, notes preservation/clearing, SpecCheck preservation + refresh-on-clear, RiskGraph shape + evidence refs, DecisionTrace weights, currency mismatch and missing-component paths. See §7 row below for exact list.
4. **Still unverified (deliberately)**: concurrency against the advisory lock. The TestClient + SAVEPOINT fixture is single-connection and would not reliably model two concurrent writers. Covered by code inspection only; scheduled for after real-DB load testing closer to 30 Nov.

### 🟡 Task 9 Slice 1 — Project Detail + Document Foundation (automated-tested; browser verification pending)

**Status: `automated-tested` for backend endpoint + listing; `automated-tested` for frontend page render / empty / error / upload flow. Not yet `manually-tested` (no browser session ran this slice).**

Files changed this slice:
- Backend: new `GET /projects/{id}/documents` in [backend/app/api/projects.py](backend/app/api/projects.py) returning the new [DocumentSummary](backend/app/schemas/document.py) schema — same seven fields as `DocumentRead` minus `storage_ref` so the storage path is never exposed. 404 on unknown project. No migration (purely additive, read-only endpoint).
- Frontend: new typed clients in [frontend/src/lib/api.ts](frontend/src/lib/api.ts) — `DocumentSummary` / `listProjectDocuments` / `DocumentExtractResult` / `extractDocument` / `ParseItemsResult` / `parseDocumentItems`. New route `/projects/:id` added in [frontend/src/routes.tsx](frontend/src/routes.tsx) pointing at the new page [frontend/src/pages/ProjectDetail.tsx](frontend/src/pages/ProjectDetail.tsx). [frontend/src/pages/Projects.tsx](frontend/src/pages/Projects.tsx) gets a one-line `Link` so the project name becomes a clickable entry into the hub.
- Tests: 3 new backend tests appended to [backend/tests/test_documents.py](backend/tests/test_documents.py); new [frontend/src/pages/ProjectDetail.test.tsx](frontend/src/pages/ProjectDetail.test.tsx) with 6 scenarios using `vi.spyOn(globalThis, "fetch")` — no new dep.

**Design-system compliance:** reuses `Panel`, `PanelHeader`, `PanelBody`, `PageHeader`, `StatusPill`, `EmptyState`, `Button`, and the `Field`/`Th`/`Td`/`InlineError`/`InlineSuccess`/`ErrorNotice` helpers exported from `Projects.tsx`. No new primitives, no new design tokens, charcoal-and-copper identity preserved.

**What slice 1 deliberately does NOT do (deferred to later slices):**
- SpecCheck surface, RiskGraph, DecisionTrace scores, Review workflow — all planned for subsequent slices under Task 9. (Match confirm/reject moved from Slice 1's "deferred" list into Slice 2.)
- `GET /suppliers` listing — not needed by this slice; `/riskgraph` already returns `supplier_name`.
- Browser verification — the user runs servers manually; this slice is `automated-tested` only.

### 🟡 Task 9 Slice 2 — BOQ, Quotation and Matching UI (automated-tested; browser verification pending)

**Status: `automated-tested` for all new endpoints and all new frontend sections; not yet `manually-tested`.**

Files changed this slice:
- Backend:
  - New [backend/app/schemas/items.py](backend/app/schemas/items.py) — `BoqItemRead` and `QuoteItemRead` (with `supplier_name` joined in at the endpoint; the model carries the name as an attribute set on the SQLAlchemy row before `model_validate`).
  - [backend/app/api/projects.py](backend/app/api/projects.py) — new routes `GET /projects/{project_id}/boq-items` (ordered by `line_no`) and `GET /projects/{project_id}/quote-items` (supplier left-join resolved in Python with a single batched `Supplier` lookup). Both 404 on missing project; both read-only.
  - [backend/tests/test_project_items.py](backend/tests/test_project_items.py) — 6 new tests. No migration.
- Frontend:
  - [frontend/src/lib/api.ts](frontend/src/lib/api.ts) — typed clients: `BoqItemRead`, `QuoteItemRead`, `listBoqItems`, `listQuoteItems`, plus matching surface — `SIMILARITY_DISCLAIMER`, `ItemMatchRead`, `MatchListResult`, `listProjectMatches`, `SuggestMatchesResult`, `suggestMatches`, `ReviewMatchInput`, `confirmMatch`, `rejectMatch`.
  - [frontend/src/pages/ProjectDetail.tsx](frontend/src/pages/ProjectDetail.tsx) — two new sections appended beneath the existing Documents + Upload grid: **Items** (two panels: BOQ items table + Quotations grouped by supplier) and **BOQ ↔ Quotation Matches** (disclaimer banner above the table, reviewer input with `localStorage` persistence, `Suggest matches` button, per-group BOQ header followed by per-match row with supplier + quote description, similarity score to 3 dp, `StatusPill` for confidence band and match status, unit/quantity mismatch flags, Confirm + Reject buttons that disable themselves when the match is already in that state).
  - [frontend/src/pages/ProjectDetail.matching.test.tsx](frontend/src/pages/ProjectDetail.matching.test.tsx) — 9 new tests using `vi.spyOn(globalThis, "fetch")`.

**Design-system compliance:** reuses `Panel`, `PanelHeader`, `PanelBody`, `StatusPill`, `Button`, `EmptyState`, `ErrorNotice`, and the `Field`/`Th`/`Td`/`InlineError`/`InlineSuccess` helpers exported from `Projects.tsx`. No new primitive, no new token. `StatusPill` kinds used: `ok` for `confirmed` / `high` confidence, `risk` for `rejected` / `low` confidence, `unknown` for `suggested` / `medium` confidence. SIMILARITY_DISCLAIMER renders in a hairline-ruled, copper-accented note above the matching table. Watermelon `table-12` was not used in this slice (existing `Th`/`Td` primitives covered the layout cleanly); still the shortlist for the future BidLevel matrix.

**Non-negotiable product rules — compliance check:**
- Similarity score never implies compliance — the disclaimer is persisted above every match table render.
- Match status is one of `suggested` / `confirmed` / `rejected`, each with a distinct pill.
- Confirmation requires an explicit reviewer name; the UI refuses to call the API otherwise and surfaces an inline error.
- Backend remains authoritative — no match status logic is duplicated in React.

**What slice 2 deliberately does NOT do (deferred to later slices):**
- RiskGraph, DecisionTrace scores, Review workflow — still deferred. (SpecCheck moved from Slice 2's "deferred" list into Slice 3.)
- Notes field on the confirm/reject form — the backend accepts optional `notes` but the UI currently sends only the reviewer. Adding a notes field is one `textarea` away; waiting until the review surface defines the broader notes UX.
- Watermelon `table-12` for the matching table — existing primitives sufficed.

### 🟡 Task 9 Slice 3 — SpecCheck surface + reviewer overrides (`automated-tested`)

Files changed: [backend/app/schemas/speccheck.py](backend/app/schemas/speccheck.py) — additive (three fields on `ComplianceCheckRead`); [frontend/src/lib/api.ts](frontend/src/lib/api.ts) — SpecCheck + override clients; [frontend/src/pages/ProjectDetail.tsx](frontend/src/pages/ProjectDetail.tsx) — new `SpecCheckSection` + `ComplianceRow` subcomponent; new [frontend/src/pages/ProjectDetail.speccheck.test.tsx](frontend/src/pages/ProjectDetail.speccheck.test.tsx) (10 tests).

Behaviour: panel runs `POST /projects/{id}/speccheck/run`, lists `GET /projects/{id}/compliance-checks` grouped by BOQ line, renders three-state `StatusPill` on `effective_result`, surfaces `AUTO:` banner when an override is active (the automated `result` stays visible and is never mutated), builds `EvidenceLink` references from `required_source_ref` + `quoted_source_ref`, and wires `POST /compliance-checks/{id}/override` for Save (any three-state) and Clear (`override_result: null`). Reviewer name required before saving. Notes assigned unconditionally on save (backend's `model_fields_set` semantics still apply — sending no field preserves prior notes; sending `null` clears; this UI always sends the current editor value).

Non-negotiable rules verified by tests: unknown never rendered as compliant; missing evidence stays unknown; override preserves original; automated and reviewer decisions clearly labelled; SpecCheck re-run preserves active overrides (test asserts `AUTO:` banner survives a `runSpecCheck` call).

**What slice 3 deliberately does NOT do:** anomaly-flag review, RiskGraph, DecisionTrace, human approval workflow. (All moved into Slice 4.)

### 🟡 Task 9 Slice 4 — RiskGraph + DecisionTrace + Anomaly review + Review Queue (`automated-tested`; re-verified 2026-11-23)

Files changed: [backend/app/schemas/anomaly.py](backend/app/schemas/anomaly.py) — four additive fields; [backend/app/api/anomaly.py](backend/app/api/anomaly.py) — peer-stats helper and batched preload in `list_project_flags`; new [backend/tests/test_anomaly_peer_stats.py](backend/tests/test_anomaly_peer_stats.py) (4 tests); [frontend/src/lib/api.ts](frontend/src/lib/api.ts) — typed clients for RiskGraph, scores, reviews, review submit, anomaly list/scan/review; [frontend/src/pages/ProjectDetail.tsx](frontend/src/pages/ProjectDetail.tsx) — three new sections (`AnomalySection`, `RiskGraphSection`, `DecisionTraceSection`) + helpers (`eligibilityKind`, `anomalyStatusKind`); [frontend/src/pages/Review.tsx](frontend/src/pages/Review.tsx) — full rewrite replacing the stub with the per-project Review Queue; new [frontend/src/pages/ProjectDetail.slice4.test.tsx](frontend/src/pages/ProjectDetail.slice4.test.tsx) (6 tests) and [frontend/src/pages/Review.test.tsx](frontend/src/pages/Review.test.tsx) (8 tests).

Behaviour:
- **Peer stats**: same BOQ line, same currency, same unit; `unit_mismatch`/`quantity_mismatch` matches excluded; non-provisional flag → confirmed peers only; provisional flag → confirmed + suggested; `peer_median_price` is `None` when fewer than two peers (honest "insufficient peers").
- **Anomaly surface**: flagged price + currency, peer median + count, status pill, `Mark OK` / `Mark issue` actions (reviewer-gated). Original method, z-score, reason stay visible after disposition — nothing erased.
- **RiskGraph surface**: per-supplier eligibility pill, gate_reasons + pending_reasons as evidence-linked lists, six risk categories (mandatory / non-mandatory / unknown / anomalies / data-gaps / single-source) with first 6 entries each + "+N more" note.
- **DecisionTrace surface**: cost basis line, weights line, table with five components + weighted score + eligibility pill; non-scoreable rows render em-dashes with the `uncomputable_reason` as the tooltip title.
- **Review Queue**: project picker → supplier picker (from RiskGraph) → eligibility + score summary + current decision + supersession history + decision form (reviewer, decision, rationale required, notes optional). 409 responses from `POST /review` surface `code` + `gate_reasons` or `pending_reasons` inside the form error block (never silently bypassed); 201/200 success surfaces `supersedes_previous_decision` honestly.

Non-negotiable rules verified by tests:
- Hard eligibility gate: 409 `ineligible_supplier` test exercises the real HTTP path.
- Pending → no approval: 409 `pending_eligibility` test exercises the real HTTP path.
- Unknown never silently compliant: RiskGraph test asserts `unknown_attributes` is a separate category; DecisionTrace test asserts missing components render as em-dash with reason attached.
- Anomaly original finding preserved: test re-checks `method · z` + `reason` text are still visible after `reviewed_ok`.
- Supersession history preserved: test asserts the "Superseded (1)" summary renders when the current review carries `superseded_snapshots`.
- Peer stats comparability: 4 backend tests cover same-currency-same-unit, EUR/coil exclusion, `unit_mismatch` exclusion, provisional widening.

**What slice 4 deliberately does NOT do:** BidLevel comparison matrix, Watermelon `table-12`, document viewer / deep-link from EvidenceLink, authentication (identity_verified stays False, warning surfaced).

### 🟡 Kaya Slice 5 — Shared Envelope + MCP server (3 read-only tools) (`automated-tested`)

**Status: `implemented` + `automated-tested` (162/0 backend, +26 new tests this slice, 0 regressions). Not yet `manually-tested` — the MCP server has not been attached to a real MCP client (Inspector, Amber) in this session.**

Files added:
- [backend/app/schemas/envelope.py](../backend/app/schemas/envelope.py) — generic `Envelope[T]` (v1.0) + `EnvelopeStatus` + `ErrorCode` + `EvidenceRef` + `UnknownField` + `ErrorDetail` + `ModelInfo` + `Provenance`. Deterministic-tool contract for `model_info` (`provider=None`, `model=None`, `local=True`, `approx_cost_usd=Decimal("0.00")`, `latency_ms: int`).
- [backend/app/mcp/__init__.py](../backend/app/mcp/__init__.py), [backend/app/mcp/server.py](../backend/app/mcp/server.py), [backend/app/mcp/__main__.py](../backend/app/mcp/__main__.py) — `MCPServer` (name `procureai`, version `0.1`) with three read-only tools: `riskgraph.get`, `decisions.scores`, `compliance.checks.list`. Each tool is a thin wrapper around an existing service (`compute_project_risks`, `compute_project_scores`, `ComplianceCheck` list query) — **no procurement logic duplicated in the MCP layer**. Advisory-lock, override preservation, three-state outputs, pending-reasons, cost-basis negotiation and provisional separation all survive because the same service functions run.
- [backend/tests/test_envelope.py](../backend/tests/test_envelope.py) (12 tests) — envelope shape, `ErrorCode` taxonomy, `model_info` defaults, generic payload round-trip, `run_id` uniqueness.
- [backend/tests/test_mcp_contract.py](../backend/tests/test_mcp_contract.py) (14 tests) — `tools/list` registers the three expected tools; `server.call_tool` round-trip via `asyncio` returns a `CallToolResult` with `structured_content` matching the envelope; REST↔MCP payload parity on the same seeded project for each of the three tools; **SpecCheck `unknown` preservation**, **eligibility `pending` preservation**, **DecisionTrace incomputable supplier `weighted_score is None` preservation** (not silently 0); `model_info` deterministic contract verified end-to-end.

Files edited:
- [backend/requirements.txt](../backend/requirements.txt) — added `mcp>=2.3,<3.0` (the official Model Context Protocol SDK; home page `modelcontextprotocol.io`).
- [backend/app/schemas/__init__.py](../backend/app/schemas/__init__.py) — re-exports the new envelope types.

**New dependency (approved):** `mcp 2.3.0` with transitive packages (`attrs 26.1.0`, `cffi 2.1.1`, `cryptography 50.0.2`, `httpcore2 2.16.2`, `httpx2 2.16.2`, `jsonschema 4.26.0`, `jsonschema-specifications 2025.9.1`, `mcp-types 2.3.0`, `pycparser 3.12`, `pyjwt 2.15.1`, `pywin32 312`, `referencing 0.37.0`, `rpds-py 2026.9.1`, `sse-starlette 3.7.0`, `truststore 0.10.5`). Note: MCP SDK v2 renamed `FastMCP` → `MCPServer`; import path is `mcp.server.mcpserver.MCPServer`.

**Memory footprint on this hardware (AMD Ryzen 7 4800H, 8 GB RAM, GTX 1650):**
- Standalone MCP server process (`python -m app.mcp`): **~90 MB** RSS.
- MCP server imported alongside FastAPI (`uvicorn` + `app.mcp.server`): **+23 MB** over the FastAPI process (180 → 204 MB).
- No LLM, no model weights — Slice 5 adds no meaningful memory pressure.

**Non-negotiable product rules — compliance check:**
- "unknown" never rendered as compliant — asserted by `test_speccheck_unknown_is_preserved_and_surfaced_in_unknowns` and surfaces inside `envelope.unknowns`.
- "pending" eligibility never silently compliant — asserted by `test_eligibility_pending_is_preserved_in_riskgraph_envelope`; envelope's `human_escalation_required` set to `True`.
- Incomputable DecisionTrace rows stay `None`, never zero — asserted by `test_decisiontrace_incomputable_supplier_weighted_score_is_none`.
- `model_info` for deterministic tools uses the exact Slice 5 contract — asserted end-to-end on a real envelope.

**Specialist version string:** `SPECIALIST_VERSION = "0.1"` in [backend/app/mcp/server.py](../backend/app/mcp/server.py). Bump intentionally when a payload shape changes.

### 🟡 Documents page — DELETE endpoint + confirm-gated UI + layout overlap fix (`automated-tested` backend; frontend test written but not executed in this session)

Files added:
- [backend/tests/test_documents.py](../backend/tests/test_documents.py) — 5 new tests: happy-path 204 + file removed from disk; 404 on missing doc; project-scoped (sibling documents and files untouched); missing-file-still-returns-204 (orphan file simulation); cascade to `boq_item` via `ondelete=CASCADE` verified by direct ORM insert + assert after delete.
- [frontend/src/pages/ProjectDetail.delete.test.tsx](../frontend/src/pages/ProjectDetail.delete.test.tsx) — 3 new tests (written, **not executed**): confirm → DELETE fired → row removed + success message; cancel → no DELETE call, row preserved; backend 500 → error surfaced, row preserved.

Files edited:
- [backend/app/api/documents.py](../backend/app/api/documents.py) — new `DELETE /documents/{document_id}` returning 204. Order: `db.delete(doc); db.commit()` first, then best-effort `file_path.unlink(missing_ok=True)`. On DB exception the handler rolls back and returns 500 (`document_delete_failed`); on file-unlink `OSError` the handler still returns 204 (the row is authoritatively gone; an orphan file is cheaper to sweep later than a lost row). Project scoping is implicit: the Document carries its own `project_id`; the endpoint accepts only the document id. Reviewer decisions in `review` (scoped to supplier) are intentionally untouched.
- [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) — new `deleteDocument(id)` client calling `DELETE /documents/{id}`; the existing `apiRequest` returns `undefined` on 204.
- [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx):
  - **Delete button** added to the `DocumentTable` ACTIONS cell with `aria-label="Delete {filename}"` + `data-testid="doc-delete-{id}"`. Confirmation is a native `window.confirm(...)` naming the filename, what the cascade removes (BOQ / quote items / matches / compliance checks / anomaly flags from this document), what it keeps (reviewer decisions), and "This cannot be undone." Button disabled while any mutation is pending for the same row.
  - **deleteMutation** invalidates every downstream query key that could carry stale data after the cascade (`project-documents`, `project-boq-items`, `project-quote-items`, `project-matches`, `project-compliance-checks`, `project-anomaly-flags`, `project-riskgraph`, `project-scores`). The React UI updates without a manual refresh.
  - **Layout overlap fix** — the DOCUMENTS + UPLOAD grid breakpoint moved from `lg:` (1024 px) to `xl:` (1280 px) so narrower desktops **stack** (no side-by-side squeeze into the ACTIONS column). At xl+ widths, the DocumentTable renders inside an `overflow-x-auto` wrapper so any overflow stays contained instead of visually bleeding over the UPLOAD panel. The ACTIONS cell now uses `flex flex-wrap justify-end gap-2` (was `inline-flex gap-2`) so the three action buttons wrap gracefully when the cell is narrow. Table switched to `table-fixed`; filename cell is `truncate` with a native `title` tooltip; ID cell is `truncate`. ACTIONS column widened from `w-[18%]` to `w-[26%]`.

Behaviour verified by automated tests:
- Happy-path DELETE returns 204 + empty body + file removed from disk + row gone from the project listing.
- Cross-project safety — sibling documents in both the same and other projects are untouched (files and rows).
- Idempotent file side — an already-missing file does not break the delete; row still goes.
- Cascade — a BoqItem inserted directly against the Document FK is removed by the DB cascade when the Document is deleted.
- 404 when the document id is unknown.

**Non-negotiable product rules — compliance check:**
- Reviewer decisions are NEVER mutated by document deletion. The `review` table is scoped to (project, supplier), not (document), and the DELETE endpoint touches neither.
- No orphaned stored files on success — file unlinks on 204; on OSError the row is still authoritative and the orphan is a reconcilable sweep task.
- No orphaned DB rows on success — the DB cascade on `boq_item` / `quote_item` / `item_match` / `compliance_check` / `anomaly_flag` removes dependent rows transactionally.
- Design-system preserved — reuses `Button variant="outline" size="sm"`, charcoal-and-copper hairlines, no new primitive, no new token. Danger affordance uses `text-[var(--danger,#9b2a2a)]` with a soft hover fallback — no new design decision.

**Known limitations / honest gaps:**
- No authentication yet: any caller with access to the project can delete any of its documents. When auth lands the DELETE endpoint should become permission-gated per the same model as writes.
- `window.confirm` is intentionally a native dialog — accessible, keyboard-friendly, and zero new UI dependency. A styled modal is a future polish.
- The frontend delete test file is written following the existing `vi.spyOn(globalThis, "fetch")` pattern but was **not run in this session** — the user runs `npm run test` in VS Code; three new tests are expected to pass but that is unverified until the user runs them.
- No migration added. Database cascades for `boq_item` / `quote_item` against `document.id` were already in place from migration 20261121_0003, and matches / compliance / anomaly cascade transitively.

### 🟡 Storage V1 — env-driven root + ephemeral-storage honesty (`automated-tested` 2026-11-24)

V1 deploys to Render Free, whose container filesystem is wiped on every cold
start and redeploy. Uploaded PDFs can therefore vanish while their `Document`
rows (and all downstream parsed data, matches, SpecCheck, reviews) remain in
Postgres. This slice does **two** things: makes the storage path configurable,
and makes the "file is gone" case fail loudly and honestly instead of
crashing.

**Files changed:**
- [backend/app/config.py](../backend/app/config.py) — new `storage_root: str = ""` setting. Empty = baked-in default; override with the `STORAGE_ROOT` env var to point at a mounted disk.
- [backend/app/storage.py](../backend/app/storage.py) — `_DEFAULT_STORAGE_ROOT` constant + `_default_root()` reader. `DocumentStore(root=None)` now resolves through `get_settings().storage_root`.
- [backend/app/api/documents.py](../backend/app/api/documents.py) — new `_require_stored_file(store, doc)` helper. Returns the on-disk path or raises **HTTP 410** with `detail="file_missing_after_restart"`. Wired into `POST /documents/{id}/extract` and `POST /documents/{id}/parse-items` in place of the raw `store.root / doc.storage_ref`.
- [backend/app/api/projects.py](../backend/app/api/projects.py) — `GET /projects/{pid}/documents/{did}/content` now returns **410** (not 404) when the project-scope check passed and the path-traversal guard passed but the file is simply not on disk. Path-traversal attempts (resolve failure or escapes root) remain **404** so we don't leak existence information.
- [frontend/src/components/ui/evidence-dialog.tsx](../frontend/src/components/ui/evidence-dialog.tsx) — recognises 410 / `file_missing_after_restart` and renders the prose message _"The stored file is no longer available — the server restarted and V1 uses ephemeral storage. Please re-upload the document to view it again."_
- [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) — `extractDetail` translates the `file_missing_after_restart` detail code into the same prose, so every other call site (Extract, Parse) surfaces the friendly re-upload prompt instead of a cryptic error code.
- [README.md](../README.md) — new "Document storage" subsection documents `STORAGE_ROOT` and the V1 ephemeral-storage limitation.

**Explicitly NOT done** (per request): no object-storage adapter, no new dependency, no automatic reseeding of synthetic PDFs over user uploads, no change to delete, upload, matching, SpecCheck, anomaly, RiskGraph, DecisionTrace, BidLevel, review, or auth code paths.

**Test commands + results (2026-11-24):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_documents.py -q` → **26 passed, 1 pre-existing warning, 2.48 s** (was 20 — +6: `test_content_returns_410_when_stored_file_missing`, `test_extract_returns_410_when_stored_file_missing`, `test_parse_items_returns_410_when_stored_file_missing`, `test_normal_flow_still_returns_200_after_guard_added`, `test_storage_root_env_override_is_honoured`, `test_storage_root_blank_falls_back_to_default`).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **257 passed, 1 pre-existing warning, 20.22 s** (was 251, +6, zero regressions; same `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation warning as before).
- `cd frontend && node_modules/.bin/vitest run` → **73 passed / 73 across 13 files, 18.01 s** (was 72, +1: `surfaces the re-upload message when /content returns 410 file_missing_after_restart`).

**Not run this turn:** `npm run build`, `npm run dev`, `pip-audit`, `npm audit`, and real-browser verification of the 410 path against a cold-started Render instance. These stay operator-run after first deploy.

**Known limitations** (`manually-tested` scope is explicitly NOT promoted here):
- A judge who uploads a document, lets Render idle to sleep, then opens the Evidence Viewer will see the re-upload prompt — not a crash. Downstream parsed data (BOQ/quote items, matches, SpecCheck rows, reviews) is unaffected because it lives in Postgres.
- Re-uploading creates a **new** Document row with a **new** `id`. Any URL/anchor a reviewer kept pointing at the old document id stays broken until re-wired manually.
- `DocumentStore.default()` caches the resolved root once per process; env changes to `STORAGE_ROOT` require a restart (expected for container deploys).
- Path-traversal 404 vs file-missing 410 split means a doctored `storage_ref` cannot be used to probe whether other documents exist via the HTTP status.

### 🟡 Auth — manual E2E verification (`manually-tested` 2026-11-24)

The Phase-1 auth surface below is `automated-tested` by 37 pytest cases.
This section records what the user ran **in a real browser against the
local dev stack this turn**, by probe, with the exact observed outcome.
Only the probes listed here are promoted to `manually-tested`; everything
else in the Phase-1 section remains `automated-tested` only.

**Environment**: local dev (Vite + uvicorn, same-origin via Vite proxy),
`APP_ENV=development`, 5 configured accounts. Not Vercel + Render.

**Scope promoted to `manually-tested` this turn:**

- **Login + `/auth/me` for all five accounts.** Each of the five
  configured accounts logged in through `/login`, landed on the
  authenticated shell, and `/auth/me` returned the account-specific
  `username`. (`judge1 .. judge5`.)
- **Missing-session 401 → redirect.** Deleting the `procureai_session`
  cookie and triggering any gated fetch produced a 401, the frontend's
  `procureai:session-expired` listener cleared the query cache, and the
  user was navigated to `/login` with `state.from` carrying the pre-logout
  path. (Approach: cookie-deletion via DevTools, safer than TTL fast-clock
  — no `.env` or settings mutation.)
- **Reviewer identity for `judge1`.** On the disposable scratch project
  `reviewer-identity-probe` (Meridian quotation only), the user typed
  `Attacker Fake` into the Reviewer input field and submitted a
  `needs_more_info` review. **Persisted row** had `reviewer=judge1`,
  `identity_verified=true`. The typed `Attacker Fake` string did not
  appear anywhere in the persisted row. Confirms the server ignores the
  body's `reviewer` field and stamps `session_user.username`.
- **Reviewer identity for `judge2` + supersession.** Logged out, logged
  in as `judge2`, resubmitted a decision for the same supplier. The new
  review carried `reviewer=judge2`, `identity_verified=true`, and
  `superseded_snapshots[0]` preserved the original `judge1` row
  (`reviewer=judge1`, original decision, original rationale, original
  `identity_verified=true`, with a `superseded_at` timestamp). Confirms
  supersession preserves history including the prior reviewer identity.

**Scope NOT promoted this turn** (still `automated-tested` only):
- Cross-origin cookie behaviour under `APP_ENV=production`,
  `SameSite=None; Secure` over the real Vercel → Render pair.
- CSRF double-submit under the browser (automated tests cover the
  middleware; a real-browser round-trip of header/cookie mismatch was not
  re-performed this turn).
- Compliance-override identity-from-session path (only the review path
  was exercised live).
- Advisory-lock concurrency on `POST /review`.
- The `xyz` project was deliberately untouched; the probe used a
  disposable scratch project only.

**Side-effects of this verification pass:**
- A scratch project named `reviewer-identity-probe` exists in the local
  dev DB with one uploaded Meridian quotation PDF and at least one
  review row for the Meridian supplier that has now been superseded.
  Dropping it later is a user action — it is never read by tests.
- No change to xyz.

**Follow-up code change in the same turn (`automated-tested`):** replaced
the outdated `REVIEW_IDENTITY_WARNING` text in
[backend/app/schemas/review.py](../backend/app/schemas/review.py) and
[frontend/src/lib/api.ts](../frontend/src/lib/api.ts). The old warning
("Until authentication lands, identity_verified is always False. Do not
rely on it as proof of identity.") was wrong once Phase 1 shipped: auth
has landed, the body `reviewer` is already ignored, and
`identity_verified` is `True` for authenticated writes. New warning
states what is actually true: the body `reviewer` is a client-supplied
label and is ignored on write; the persisted reviewer is the signed-in
account's username; `identity_verified=True` proves a valid signed
session, not that any specific individual approved, because accounts may
be shared credentials. New `test_review_identity_warning_is_honest_about_current_state`
in [backend/tests/test_auth.py](../backend/tests/test_auth.py) pins the
warning against drift back to the pre-auth phrasing.

The `IDENTITY_VERIFIED = False` module-level constant in
[backend/app/schemas/review.py](../backend/app/schemas/review.py) and the
two shortcut docstrings that still read "until authentication lands" in
[backend/app/api/reviews.py:13](../backend/app/api/reviews.py) and
[backend/alembic/versions/20261122_0006_review.py:20](../backend/alembic/versions/20261122_0006_review.py)
were intentionally left in place for this turn — flipping the constant
cascades through 7+ files and 2 tests (`test_identity_verified_is_shared_and_false`,
`test_both_endpoints_reference_the_same_identity_constant`) and is
scoped as its own cleanup task. The authenticated write handlers stamp
`identity_verified=True` directly on the row, independently of the
constant, so no runtime behaviour depends on the stale default.

**Test commands + results (2026-11-24, after warning-text change):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_auth.py tests/test_compliance_override_property.py tests/test_task8_review_cleanup.py tests/test_task8_integration.py -q` → **68 passed, 2.30 s** (37 auth + 9 override-property + 8 review-cleanup + 14 integration; the new `test_review_identity_warning_is_honest_about_current_state` is included).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **251 passed, 1 pre-existing warning, 19.48 s** (was 250, +1 new honesty pin test, zero regressions; same `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation warning as before).
- `cd frontend && node_modules/.bin/vitest run` → **72 passed / 72 across 13 files, 17.40 s** (unchanged — mock-driven `identity_warning` strings in the Review tests are not pinned to the constant).

**Not run this turn:** `npm run build`, `npm run dev`, Playwright E2E (still not scaffolded), `pip-audit`, `npm audit`. These remain explicit user-run checks.

### 🟡 Auth — five independent accounts (`automated-tested` 2026-11-24)

Files touched: [backend/app/config.py](../backend/app/config.py) (10 numbered env fields `procureai_user_{1..5}_username/_password`; dropped `procureai_auth_username/password`; new `Settings.credentials()` returns `{username: password}` for fully-configured slots and raises `RuntimeError` on half-configured slots or duplicate usernames); [backend/app/auth.py](../backend/app/auth.py) (`verify_password` now consults the credential map, constant-time compare with a length-matched filler so unknown-username and wrong-password take the same path); [backend/app/main.py](../backend/app/main.py) (calls `settings.credentials()` at module scope → fail-fast on bad env); [backend/tests/conftest.py](../backend/tests/conftest.py) (seeds five `PROCUREAI_USER_i_*` pairs; `client` fixture logs in as **testuser1**); [backend/tests/test_auth.py](../backend/tests/test_auth.py) (literals swapped to `testuser1/testpass1`; **new parametrised test** proves accounts 1–5 all log in and `/auth/me` returns the account-specific username; new tests for half-configured slot, duplicate usernames, two concurrent sessions, per-account reviewer identity).

**Env vars (retired vs new):**
- Retired: `PROCUREAI_AUTH_USERNAME`, `PROCUREAI_AUTH_PASSWORD`.
- New: `PROCUREAI_USER_1_USERNAME`, `PROCUREAI_USER_1_PASSWORD`, …, `PROCUREAI_USER_5_USERNAME`, `PROCUREAI_USER_5_PASSWORD`. Any pair with both fields empty is an unused slot. A pair with exactly one field set is a hard startup error. Duplicate usernames across slots are a hard startup error.
- Unchanged: `PROCUREAI_SESSION_SECRET`, `PROCUREAI_SESSION_TTL_SECONDS`, `ALLOWED_ORIGINS`, `APP_ENV`.

**Preserved end-to-end**: session signing (same HMAC-SHA256 scheme), CSRF double-submit, logout, expiry, reviewer-identity-from-session. Zero behavioural change to scoring, matching, SpecCheck, DecisionTrace, BidLevel, review gating, override preservation, or supersession history.

**Test commands + results (2026-11-24):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_auth.py -q` → **37 passed, 6.32 s** (was 28 — +9: five-accounts parametrize + half-configured + duplicate + concurrent-sessions + per-account identity).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **250 passed, 1 pre-existing warning, 20.58 s** (was 241, +9). The previously-persisted-reviewer assertion in `test_review_writes_reviewer_from_session_ignoring_client_body` now expects `"testuser1"`; existing Task-8 integration tests keep passing because the fixture still logs in automatically.
- `cd frontend && node_modules/.bin/vitest run` → **72 passed / 72 across 13 files, 22.63 s** (unchanged; no frontend code paths touched).

**Not manually-tested** in a browser this turn.

**Limitations / risks**:
- Five shared credentials still each have the same "shared-password tier" caveats as before — a credential leak compromises every write by whoever holds it.
- Startup-fail on misconfiguration is a feature for operators but means a typo in one of the ten env vars during deploy prevents the service from booting. Run the manual verification checklist for each configured account after deploy.
- `verify_password`'s filler padding equalises the compare length but Python-level dict lookup for `expected = creds.get(username)` runs in different time from a true account lookup. The known-unknown vs known-known timing gap is below HTTP noise over a public network; attackers can't resolve it in practice, but it's not a formal constant-time guarantee.

### 🟡 Authentication + authorization — Phase 1 (`automated-tested` 2026-11-24)

**Files added**: [backend/app/auth.py](../backend/app/auth.py) (stdlib HMAC session + CSRF helpers; **no new deps**); [backend/app/api/auth.py](../backend/app/api/auth.py) (`POST /auth/login`, `POST /auth/logout`, `GET /auth/me`); [backend/tests/test_auth.py](../backend/tests/test_auth.py) (28 tests); [frontend/src/pages/Login.tsx](../frontend/src/pages/Login.tsx); [frontend/src/components/common/AuthGate.tsx](../frontend/src/components/common/AuthGate.tsx); [frontend/src/pages/Login.test.tsx](../frontend/src/pages/Login.test.tsx); [frontend/src/components/common/AuthGate.test.tsx](../frontend/src/components/common/AuthGate.test.tsx).

**Files touched** (additive, no logic churn):
- [backend/app/config.py](../backend/app/config.py) — `PROCUREAI_AUTH_USERNAME`, `PROCUREAI_AUTH_PASSWORD`, `PROCUREAI_SESSION_SECRET`, `PROCUREAI_SESSION_TTL_SECONDS` (default 28800), `ALLOWED_ORIGINS` (comma-sep) added. Defaults empty; login refuses when secret/creds unset.
- [backend/app/main.py](../backend/app/main.py) — CSRF middleware registered (inside CORS so preflight is unaffected); env-driven CORS with tight methods/headers; **`/docs`, `/redoc`, `/openapi.json` disabled when `APP_ENV=production`**; `_PROTECTED = [Depends(require_session)]` attached to every one of the 7 feature routers; auth router registered without the dependency. `/health` + `/health/db` stay open; `/health/db` no longer returns the DB name.
- [backend/app/api/reviews.py](../backend/app/api/reviews.py) — `submit_review` now takes a `require_session` dependency; **the body's `reviewer` field is ignored** and the reviewer stored on the row is the session username; `identity_verified=True` is stamped from inside the handler.
- [backend/app/api/speccheck.py](../backend/app/api/speccheck.py) — same pattern for `POST /compliance-checks/{id}/override`.
- [backend/tests/conftest.py](../backend/tests/conftest.py) — new `anonymous_client` fixture (for auth-flow tests); existing `client` now auto-logs in and auto-attaches the CSRF header on unsafe requests. Three existing Task-8 assertions flipped from `identity_verified is False` → `True` to match the new "session validated" semantic. **No behavioural change to any service.**
- [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) — `apiRequest` adds `credentials: "include"`, attaches `X-CSRF-Token` on POST/PUT/PATCH/DELETE from the `procureai_csrf` cookie, dispatches a global `procureai:session-expired` event on 401 (except for `/auth/*` probes), plus typed `login` / `logout` / `whoami` clients.
- [frontend/src/routes.tsx](../frontend/src/routes.tsx) — `/login` route outside the gate; all other routes wrapped in `<AuthGate><AppShell /></AuthGate>`.
- [frontend/src/components/layout/Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx) — Logout button at the bottom (calls `/auth/logout`, clears cache, navigates to `/login`).

**Security properties enforced:**
- **Session cookie** `procureai_session`: HMAC-SHA256 signed over `username:iat:nonce` with `PROCUREAI_SESSION_SECRET`. `HttpOnly`. `SameSite=None; Secure` in production (so Vercel → Render cross-site works); `SameSite=Lax` + non-Secure in development (so http://testserver + localhost work). TTL defaults to 8 h — validated server-side on every request.
- **CSRF double-submit** `procureai_csrf`: JS-readable, derived deterministically as `HMAC(secret, "csrf:" + session_nonce)` — unforgeable without the secret and bound to the specific session. Middleware checks `X-CSRF-Token` header == `procureai_csrf` cookie AND matches the expected HMAC on every POST/PUT/PATCH/DELETE. Mismatch → `403 csrf_token_invalid`. `OPTIONS` and `/auth/login` bypass (preflight + no-session-yet cases).
- **Router-level `require_session`**: applied to every APIRouter — projects, suppliers, documents, matches, speccheck, anomaly, reviews. Health endpoints and `/auth/login` are the only unauthenticated routes.
- **Reviewer identity**: derived from the authenticated session, **never** the client body. The write handlers (`submit_review`, `override_compliance_check`) overwrite `payload.reviewer` with `session_user.username`.
- **Shared-credential limitation**: documented. `GET /auth/me` returns `username` + `shared_credential_warning`. The review schema's existing `identity_warning` remains the UI-facing honest disclosure.
- **Credential check**: constant-time comparison on both username and password; the same `invalid_credentials` detail for all failures (no username enumeration).
- **OpenAPI hidden in production** via `docs_url=None, redoc_url=None, openapi_url=None` when `APP_ENV=production` — verified by reload test.
- **`/health/db`** no longer discloses the database name (returns `{"status":"ok","database":"ok"}`); 503 branch drops the exception class name.
- **Logout**: deletes both cookies with the same attributes used at set-time.

**Not in scope (documented, not implemented)**: per-user identity, OAuth/SSO, password reset, audit-event table, rate limiting, HTTPS redirect (terminates at ingress).

**Test commands + results (2026-11-24):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_auth.py -q` → **28 passed, 1.46 s** (unauth → 401 across all 11 parametrized endpoints; health public; login success + cookies; wrong password → 401; wrong username → 401 with same detail; tampered cookie → 401; expired session → 401 via fast clock; CSRF GET bypasses; CSRF POST missing → 403; CSRF POST mismatched → 403; CSRF DELETE missing → 403; CSRF match → mutation succeeds; logout clears cookies + subsequent 401; reviewer body ignored, session username persisted; override reviewer ditto; `/openapi.json` None under `APP_ENV=production`).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **241 passed, 1 pre-existing warning, 18.86 s** (was 213, +28, zero regressions). The three Task-8 assertions flipped from "identity_verified is False" → "True" are the only behavioural test updates needed.
- `cd frontend && node_modules/.bin/vitest run src/pages/Login.test.tsx src/components/common/AuthGate.test.tsx` → **5 passed, 0.92 s**.
- `cd frontend && node_modules/.bin/vitest run` → **72 passed / 72 across 13 files, 14.88 s** (was 67, +5).

**Manual verification — NOT performed this turn.** Security correctness is asserted by tests only. Verifying nothing was missed requires a browser session plus a probe with `curl` from an unauthenticated client.

**Known limitations and risks**:
- Shared credential ⇒ no per-reviewer accountability; `identity_verified=True` means "session was signed by our secret", not "person X is the reviewer".
- Double-submit protection relies on same-origin policy preventing attackers from reading `procureai_csrf`. Any XSS (not currently present in the codebase) would defeat both cookies.
- Session is stateless — logout clears cookies on the client but a stolen cookie remains valid until TTL. Not a V1 blocker; V2 can add a server-side revocation list if needed.
- Existing tests relied on the `client` fixture; a few mutating-flow tests still pass `reviewer: "Gyan"` in bodies; the field is now ignored silently. Honest behaviour; no test depended on the body-reviewer-being-persisted shape.

### 🟡 Collapsible project navigation menu (`automated-tested` 2026-11-23)

Files changed: [frontend/src/components/layout/Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx) (rewrite: Projects group now collapsible with per-project expand; project rows list the 8 section anchors + Review & Approval link; exports `PROJECT_SECTIONS` for reuse by tests); [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx) (each section wrapped in `<section id="sec-<slug>">`; new `useEffect(..., [location.hash, location.key])` scrolls the hash target into view after mount); [frontend/src/pages/Review.tsx](../frontend/src/pages/Review.tsx) (reads `?project=<id>` via `useSearchParams` so the sidebar's Review & Approval link pre-selects the project); [frontend/src/components/layout/Sidebar.test.tsx](../frontend/src/components/layout/Sidebar.test.tsx) (new, 7 tests).

**Behaviour**
- Sidebar's "Projects" row has a chevron toggle (`aria-expanded`, keyboard-focusable, `data-testid="sidebar-projects-toggle"`); defaults to expanded.
- Each fetched project has its own chevron toggle (`data-testid="sidebar-project-toggle-<id>"`), defaults collapsed.
- Expanded project reveals **9 links**: the 8 in-page section anchors (Documents, BOQ & Quotations, Matching, SpecCheck, Anomaly Detection, RiskGraph, BidLevel, DecisionTrace) + Review & Approval (a route jump to `/review?project=<id>`).
- Section links use `/projects/<id>#sec-<slug>` — the project id is baked in per-link, so two projects can't share section state.
- Active-project highlight derived from `useLocation().pathname`; active-section highlight derived from `useLocation().hash`.
- No existing routes / pages / API behaviour changed. Review.tsx accepts a new optional `?project=<id>` query without changing its existing flow.
- Projects list fetched via the existing `listProjects` client, same query key as other callers → React Query dedupes.

**Design-system compliance**
- Reuses existing `cn` + Tailwind design tokens (`--color-accent`, `--color-muted-foreground`, `--color-border`, `--color-card`). No new primitive.
- Chevron icons from `lucide-react` (already imported elsewhere).
- Section labels use the existing font-mono uppercase/tracking idiom matching panel-header styling.

**Accessibility**
- Every toggle is a `<button type="button">` with `aria-expanded` + `aria-controls` referencing its region id. Tab-focusable; Enter/Space activates.
- Every subsection link is a `NavLink` (semantic `<a href>`) — Tab-reachable, screen-reader-announced.
- Collapsed content is unmounted (not hidden with CSS) so AT doesn't announce invisible items.

**Test results (2026-11-23):**
- `cd frontend && node_modules/.bin/vitest run src/components/layout/Sidebar.test.tsx` → **7 passed, 0.65 s**.
- `cd frontend && node_modules/.bin/vitest run` → **67 passed / 67 across 11 files, 13.54 s** (was 60, +7).
- Backend untouched — still **213/0**.

**Not manually-tested** in a browser this turn.

**Limitations / risks**
- Sidebar is hidden below `md` breakpoint (unchanged from before); mobile menu is not part of this slice.
- The scroll effect relies on `document.getElementById`; if a section is `enabled={projectKnown}` and the project query is still loading when the hash arrives, the 120 ms deferred scroll may miss. Users can click the sidebar link again — second click succeeds. Acceptable for V1.
- `PROJECT_SECTIONS` is the single source of truth for the 8 section slugs/labels; it must stay aligned with the `<section id>` wrappers in ProjectDetail. A rename on one side without the other produces a dead link (no runtime error, just a silent no-op on scroll).

### 🟡 SpecCheck terminology — `trip_type` + `finish` specificity ladders (`automated-tested` 2026-11-23)

Files changed: [backend/app/services/speccheck_rules.py](../backend/app/services/speccheck_rules.py) (+ two `SEMANTIC_RULES` entries + `_norm_specificity` helper + `specificity_ladder` branch in `compare_attribute`); [backend/tests/test_speccheck_rules.py](../backend/tests/test_speccheck_rules.py) (new, 12 tests); [backend/tests/test_speccheck.py](../backend/tests/test_speccheck.py) (allow-list the new rule type in `test_tolerance_map_has_no_unvalidated_numeric_tolerances`).

**Root causes** (three SpecCheck issues the reviewer flagged on the live `xyz` project):
- **BOQ-004 Northstar** `trip_type`: required `"electronic_LSIG"`, quote `"electronic"`. Default comparator did exact-string compare → `non_compliant`. The honest three-state answer is **`unknown`** (quote confirms the base trip type but not the LSIG qualifier). Fixed by a new `specificity_ladder` rule entry for `trip_type` with `strict=["electronic_lsig","electronic+lsig","lsig"]`, `base=["electronic"]`.
- **BOQ-009 Northstar** `finish`: required `"hot_dip_GI"`, quote `"GI"`. Same shape — now `unknown` (bare "GI" does not confirm hot-dip) via the `finish` ladder (`strict=[hot_dip_gi, hot_dip_galvanized/-ised, hot-dip galvanised/-ized, hdg]`, `base=[gi, galvanized, galvanised, galv]`, normalised case-insensitive and dash/space-folded).
- **BOQ-009 Meridian** `finish`: dataset has Meridian quoted as `"GI"` too; with the new rule it also becomes `unknown` rather than `non_compliant`. The reviewer's remark "quotation explicitly says hot-dip galvanised" refers to the quote PDF's free text; the parsed `datasheets.json` attribute for Meridian line 9 is `"GI"` — that is a **dataset-authoring inconsistency** between the PDF prose and the structured attribute seed, not a comparator bug. The ladder correctly refuses to promote "unknown" to "compliant" without evidence; if the Meridian PDF was intended to carry `"hot_dip_GI"`, the fix is in `datasets/synthetic/electrical-v1/source/datasheets.json`, not in code.

**Comparator behaviour (unchanged for everything else):**
- Required-value outside the ladder (e.g. `trip_type="thermal-magnetic"`) falls through to the exact-match default — BOQ-001 through BOQ-003 keep their existing results. Guarded by `test_speccheck_confirmed_match_writes_authoritative_rows` (continues to assert `compliant >= 5` on BOQ-001).
- IP ladder, exact-match on unrelated attributes, "missing in quote → unknown" short-circuit — all unchanged.
- `rule_applied` is now populated (`"trip_type"` / `"finish"`) for these attributes — a downstream UI can show which rule fired.

**No change** to matching, scoring, eligibility, approval, override preservation, DecisionTrace, anomaly, RiskGraph, or BidLevel logic.

**Test commands + results (2026-11-23):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_speccheck_rules.py tests/test_speccheck.py -q` → **27 passed, 3.10 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **213 passed, 1 pre-existing warning, 16.02 s** (was 200, +12 new rule tests + 1 refactored).

**Not manually-tested** this turn (no browser / no SpecCheck re-run on the live project). The live project still carries the old compliance_check rows; a `POST /projects/{id}/speccheck/run` will refresh them under the new rules.

**Limitations / risks:**
- Synonym tables are deliberately small — only the attribute values seen in the synthetic dataset plus their common spellings. A real deployment that sees `"HDG per ISO 1461"` or `"Zn hot-dip"` will land outside both sets and return `non_compliant`. Expand synonyms as new vocabularies appear; each entry is a 1-line addition.
- The specificity ladder is **two-tier only** (strict ⊃ base). A three-tier ladder (e.g. `electronic_LSIG ⊃ electronic ⊃ generic_trip`) would need a new rule type.
- Live DB's existing compliance_check rows still show the old non_compliant verdict until a SpecCheck re-run.

### 🟡 BidLevel — commercial comparison matrix (`automated-tested` 2026-11-23)

Files added: [backend/app/schemas/bidlevel.py](../backend/app/schemas/bidlevel.py); [backend/app/services/bidlevel.py](../backend/app/services/bidlevel.py); [backend/tests/test_bidlevel.py](../backend/tests/test_bidlevel.py) (9 tests); [frontend/src/pages/ProjectDetail.bidlevel.test.tsx](../frontend/src/pages/ProjectDetail.bidlevel.test.tsx) (5 tests).

Files edited: [backend/app/api/projects.py](../backend/app/api/projects.py) (+ `GET /projects/{id}/bidlevel`); [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) (+ `BidLevelResponse` types + `getBidLevel`); [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx) (new `BidLevelSection` + `BidLevelCellTd` appended after `DecisionTraceSection`); [frontend/src/pages/ProjectDetail.delete.test.tsx](../frontend/src/pages/ProjectDetail.delete.test.tsx) (test fixtures add a shaped bidlevel envelope in the catch-all handler).

**Behaviour** — read-only pivot. Each cell says whether it's **landed** (all of `discount_pct` / `tax_pct` / `freight` present), **quoted** (missing one or more; names which), or **uncomparable** with reasons: `unit_mismatch`, `quantity_mismatch`, `suggested_only`, `currency_mismatch_with_line_group`. Null cells render as **"— not quoted"** (honest unknown, never zero). Project-level BOQ-line warnings surface `cross_currency_in_line:...` and `no_confirmed_match_for_line`. Lead time + warranty appear as secondary info per cell (not part of price arithmetic). Supplier columns carry an eligibility tag and a cost-basis summary; ineligible suppliers are **tagged**, not filtered out. No ranking is computed; DecisionTrace still owns scoring.

**Live DB snapshot (pre-coding sanity check, 2026-11-23):** 43 quote items, all INR (no live cross-currency case — tests construct one), freight = 0/43 populated (so landed_cost is uncomputable project-wide — BidLevel correctly shows `quoted · missing freight`), discount_pct = 12/43, tax_pct = 43/43; 37 confirmed matches, 1 unit_mismatch, 2 quantity_mismatch — all surface honestly in the matrix.

**No logic reused from scratch** — service imports `_line_quoted_subtotal` and `_line_landed_total` from `decisiontrace.py` and `compute_project_risks` from `risk.py`. **No scoring, eligibility, matching or approval change.**

**Test commands + results (2026-11-23):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_bidlevel.py -v` → **9 passed, 1.15 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **200 passed, 1 pre-existing warning, 13.70 s** (was 191, +9).
- `cd frontend && node_modules/.bin/vitest run src/pages/ProjectDetail.bidlevel.test.tsx` → **5 passed, 5.15 s**.
- `cd frontend && node_modules/.bin/vitest run` → **60 passed / 60 across 10 files, 12.78 s** (was 55, +5).

**Not manually-tested** in the browser this turn.

**Known gaps**: all confirmed INR means the live run will show `quoted · missing freight` everywhere; cross-currency and unit-mismatch cells are exercised by tests, not by live clicks. The `suggested_only` path is tested, but the Northstar coil row is confirmed (post-ack) so live demos will show `unit_mismatch` not `suggested_only`.

### ✅ Task 9 Slice 5 — PDF evidence viewer, Phase 1 (`automated-tested` + `manually-tested` 2026-11-23)

Files: `backend/app/api/projects.py` (+`GET /projects/{pid}/documents/{did}/content`, inline PDF via FileResponse, 404 on missing or project-mismatch, 415 on non-PDF, path-traversal defended by `resolve()` + `is_relative_to(root)`); `backend/tests/test_documents.py` (+6 tests); `frontend/src/components/ui/evidence-dialog.tsx` (new, blob-URL + iframe + Esc / click-outside close + revokeObjectURL cleanup); `frontend/src/components/ui/evidence-link.tsx` (+`data-testid` passthrough); `frontend/src/lib/api.ts` (+`documentContentUrl`); `frontend/src/pages/ProjectDetail.tsx` (`EvidenceContext` + `EvidenceOrInert` + root-level boq/quote/documents maps + viewer state + 6 EvidenceLink call sites rewired across SpecCheck and RiskGraph); `frontend/src/pages/ProjectDetail.evidence.test.tsx` (new, 5 tests).

**Automated tests (unchanged since 2026-11-22):**
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **191 passed, 1 pre-existing warning, 13.08 s**.
- `cd frontend && node_modules/.bin/vitest run` → **55 passed across 9 files, 10.17 s**.

**Follow-up patch applied 2026-11-23 (ahead of manual verification):**
- Chrome "This page has been blocked by Chrome" interstitial: iframe `sandbox` attribute removed — Chrome's built-in PDF viewer refuses to render inside sandboxed frames; our blob is same-origin trusted PDF bytes from our own backend, so no security loss. Response headers unchanged (`Content-Type: application/pdf`, `Content-Disposition: inline`, `X-Content-Type-Options: nosniff`).
- Label vs filename mismatch ("DATASHEET P.1 L4" over `quotation_northstar.pdf`): `evidenceRefLabel` hard-coded "DATASHEET" on the quote side, but SpecCheck's `quoted_source_ref` points into the `quote_item`'s own PDF (a supplier quotation), never a separate datasheet. Resolver + fetched document were already correct; renamed the label to **"QUOTE"**. Test fixtures `ProjectDetail.speccheck.test.tsx` and `ProjectDetail.slice4.test.tsx` updated to the new label text. Backend untouched; SpecCheck rules untouched.

**Manual browser verification — 2026-11-23 (recorded by user):**
- PDF viewer opens correctly in Chrome.
- BOQ-side evidence opens the BOQ PDF at the referenced page.
- Quote-side evidence opens the correct supplier quotation PDF, confirmed for **Northstar**, **Volteq**, and **Meridian**.
- Multiple source references within a single project resolve to their correct documents (no cross-supplier leakage).

**Limitations (open, not fixed in this slice):**
- The viewer opens the PDF at the referenced `page_no` but does **not** highlight or scroll to the exact source line. The parser captures line-level coordinates (`raw_text`, `line_no`) but Phase 1 deliberately uses the browser's built-in viewer and the `#page=N` fragment only; in-page highlighting would require a `pdfjs-dist` / `react-pdf` migration (not approved).
- **Safari** page-navigation behaviour remains unverified — Safari's PDF viewer historically ignores `#page=N`. If Safari support becomes required, the dialog will need an explicit page-navigation control.

**SpecCheck follow-up (noted, not addressed here):** reviewer flagged terminology inconsistency between parsed values like `hot_dip_GI` and `GI` in BOQ / quote attributes. Needs a rule-registry or normalisation review in SpecCheck. **No compliance-logic change is made in this documentation update** and no override is recorded; tracked for a dedicated slice.

---

### 🟡 Attribute seed — validated + idempotent (`automated-tested` + live run)

Files changed: [backend/app/services/attribute_seed.py](../backend/app/services/attribute_seed.py) — added `SeedValidationError`, `SeedOutcome`, `_validate_boq_mapping`, `seed_project_attributes`. Service now **refuses to write** on duplicate or missing BOQ mappings (raises `SeedValidationError` with the specific error codes); extras in the file surface as warnings. Delegates the actual writes to the pre-existing `seed_boq_attributes_from_file` / `seed_quote_attributes_from_file` — no logic change there. Writes only `BoqItem.attributes` / `QuoteItem.attributes`; never touches `item_match`, `review`, `compliance_check`. [backend/tests/test_attribute_seed.py](../backend/tests/test_attribute_seed.py) — 5 new tests: happy path + preserving unrelated rows, missing entry → raise + no writes, duplicate → raise + no writes, extras → warning only, idempotent rerun preserves override + reviewer stamps.

**Live run result (explicit user permission in-turn)**: seeded the 'xyz' project (`92b4b8ce-…`) from `datasets/synthetic/electrical-v1/source/{boq_attributes,datasheets}.json`. **boq_updated=15, quote_updated=43, warnings=[]**. Zero compliance_check / review / match rows mutated.

**What this does NOT do**: no new endpoint, no HTTP surface. Reseeding is a one-off Python invocation of `seed_project_attributes(db, project_id, boq_file, quote_file)`. A future admin-only endpoint can wrap it when needed.

**What slice 5 deliberately does NOT do (deferred to later slices):**
- Write tools (approve supplier, record override via MCP) — would require authN/authZ + `IDENTITY_VERIFIED` flip; post-Kaya at the earliest.
- Streamable HTTP transport — only stdio is wired. HTTP transport exists in the SDK but requires auth.
- Benchmark harness — deferred to Slice 6 to land alongside the first new specialist (Lead-time Prediction).
- Local LLM — deferred to Slice 7 (offline deployment).
- Frontend surface — React UI unchanged. MCP is for machine clients; humans continue to use the Review hub (Slice 4).
- Document viewer / EvidenceLink deep-link — unchanged from Slice 4.

**Known limitations / honest gaps:**
- No real MCP client has attached to the server in this session; `call_tool` is exercised in-process only. Attaching the MCP Inspector (`npx @modelcontextprotocol/inspector .venv/Scripts/python.exe -m app.mcp` from `backend/`) is the recommended manual verification.
- Authentication: tools are read-only and unauthenticated. The `shortcut:` comment in `backend/app/mcp/server.py` names this. No MCP write tool may land without first wiring a `token_verifier` through `MCPServer(...)` and flipping `IDENTITY_VERIFIED`.
- Alignment with Amber's actual client envelope expectation is unverified — the envelope shape proposed in Kaya §4B is implemented, but a round-trip with Amber would be the real confirmation.
- Pre-existing `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation warning at [backend/app/api/documents.py:53](../backend/app/api/documents.py:53) still surfaces (1 warning, not new).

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

- **Stage:** Kaya alignment phase. Task 9 Slices 1–4 landed; **Slice 5
  (Shared Envelope + MCP server, 3 read-only tools)** landed and is
  `automated-tested` (backend 162/0, +26 new tests, 0 regressions). One
  new dependency approved and installed: `mcp 2.3.0`. No migration. No
  frontend changes. The React UI is unchanged.
- **Project direction (2026-11-22):** the Kaya AI Grand Challenge remains
  the north star. Requirements + confirmed architectural decisions (MCP,
  shared output envelope, private/offline deployment, shared intelligence
  architecture) live in [docs/KAYA_CHALLENGE.md](KAYA_CHALLENGE.md).
  **MCP server + shared envelope: implemented** (Slice 5). Still not
  implemented: Lead-time Prediction (Slice 6), offline deployment (Slice
  7), Alternative Finder, Vendor Discovery, Vendor Trust, per-specialist
  benchmarking harness. Gap assessment in
  [docs/KAYA_GAP_ASSESSMENT.md](KAYA_GAP_ASSESSMENT.md).
- **Current task:** none in flight. Awaiting user go-ahead on Slice 6
  (Lead-time Prediction specialist + benchmark harness skeleton) or the
  frontend verification pass.

### Task 9 Slice 4 — verification caveats (preserved verbatim)

Slice 4 is `implemented` + `automated-tested` only. **Not** manually
browser-tested. The following gaps are open and must not be retroactively
marked complete:
- No browser / manual verification happened in that session.
- Advisory-lock concurrency protection on `POST /review` remains
  code-inspection-only.
- ~~Reviewer identity remains unverified (`identity_verified=false` on every
  write; UI surfaces `REVIEW_IDENTITY_WARNING`).~~ **Superseded 2026-11-24
  by Phase-1 auth:** the persisted reviewer is the signed-in account's
  username, `identity_verified=true` for authenticated writes, and the
  Review UI's `REVIEW_IDENTITY_WARNING` now states the current honest
  caveat (shared credentials, not per-person identity). Verified manually
  this turn for judge1 + judge2 including supersession.
- EvidenceLink is label-only; document deep-links are deferred.
- Anomaly peer-price calculation loads all quotes and matches per project
  (linear growth; worth revisiting at larger scale).
- Peer-price display uses the ORM-returned Decimal scale (cosmetic).
- Pre-existing warnings (StarletteDeprecationWarning for httpx in the
  TestClient; `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation at
  [backend/app/api/documents.py:53](../backend/app/api/documents.py:53)).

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
- ~~**Task 8 migration `20261122_0006` is written but NOT applied.**~~ Applied;
  current head is `20261122_0006`.
- Advisory-lock concurrency protection on `POST /suppliers/{sid}/review` is
  **code-inspection only**. The TestClient/SAVEPOINT fixture is single-connection
  and cannot reliably model two concurrent writers. To be validated during
  real-DB load testing closer to 30 Nov.

**No known bugs.** Issue K (silent discard of a second confirmed match on one BOQ line)
was identified in the Task 8 self-inspection and fixed in this task — see the Task 8
section above. Full backend suite is green against the live DB (123/0).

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
| 22 Nov | Task 6 — BOQ↔quote matching (TF-IDF + cosine), after `alembic upgrade head` → `20261122_0004 (head)` | **57 passed, 2 warnings, 4.66 s.** 16 new matching tests: BOQ-001 ↔ MCCB quote matches on top; scores all ∈ [0, 1] with correct `confidence_band`; `metre` vs `coil` → `unit_mismatch=true`; 240 m vs 200 m → `quantity_mismatch=true`; status never auto-'confirmed' (including the 3P-vs-4P near-miss); empty project returns `no_boq_items_with_description`; BOQ-without-quotes returns `no_quote_items_with_description`; BOQ items with blank descriptions are counted in `boq_items_without_description:<n>` and skipped; 404 on unknown project; 422 on out-of-range `top_k`; repeat `/suggest` creates 0 new rows (idempotent); `confirmed` and `rejected` rows survive re-runs; confirm/reject stamp reviewer + UTC timestamp; `GET /projects/{id}/matches` returns sorted list with the disclaimer. New dep `scikit-learn 1.9.1` (approved) + transitive. |
| 22 Nov | Task 6 review — explicit rollback test (`pytest tests/test_matching.py -v`) | **17 passed, 1 warning, 3.17 s.** Added `test_suggest_matches_rolls_back_on_mid_run_failure`: monkeypatches `_clamp_score` to raise after 3 calls, expects HTTP 500 with `detail="matching_failed"`, asserts `call_count > 3` (fault actually fired mid-run), then after `expire_all()` asserts zero `item_match` rows survive for the project. Matching algorithm untouched. |
| 22 Nov | Task 7 — SpecCheck + Anomaly, after `alembic upgrade head` → `20261122_0005 (head)` | **First run: 83 passed / 4 failed, 10.98 s.** Four failures diagnosed: 3 anomaly-end-to-end tests built the peer group around BOQ-006 cable, where Northstar's `coil` row is honestly excluded (unit mismatch), leaving n=2 — too few for MAD; 1 speccheck comparator assertion encoded the wrong expectation about `"100" == 100` (the implementation reasonably treats them as equal via string fallback). **Fixes:** service `n<2` → `n<3` for `insufficient_peers`; three anomaly tests re-anchored to BOQ-013 capacitor bank (3 same-unit peers, Meridian 215k low outlier); one comparator test assertion rewritten to match actual behaviour. Added `test_scan_cable_group_has_too_few_peers_warning` to cover the honest-skip case. **Second run: 88 passed, 2 warnings, 10.13 s.** 31 new Task 7 tests (14 SpecCheck + 17 Anomaly) + 57 pre-existing all green. |
| 22 Nov | Task 8 Issue K fix — `pytest tests/test_risk_eligibility.py -v` | **5 passed, 1 warning, 0.05 s.** Pure unit tests of `_compute_eligibility` using transient ORM instances (no DB required, so runnable without migration `20261122_0006`): `test_single_confirmed_match_compliant_is_eligible`, `test_single_confirmed_match_non_compliant_is_ineligible` (guards the one-match gate path), `test_multiple_confirmed_matches_for_boq_line_is_pending` (asserts the new `multiple_confirmed_matches_for_boq_line` pending reason carries every `item_match_id`), `test_multiple_confirmed_matches_does_not_silently_pick_one` (two confirmed matches disagreeing on `compliant` vs `non_compliant` still yields pending with the new reason, never ineligible from the disagreeing row), `test_multiple_confirmed_matches_blocks_approval_gate` (mirrors the gate in `submit_review` and asserts an approval cannot proceed). No feature code outside `_compute_eligibility` changed. |
| 22 Nov | Task 8 cleanup Issues 2–7 — `pytest tests/test_risk_eligibility.py tests/test_compliance_override_property.py -v` | **13 passed, 1 warning, 0.08 s.** The 5 Issue K tests re-pass through the new `c.effective_result` property path. 8 new unit tests exercise: `effective_result` returns override when set / falls back when None / accepts "unknown" override (Issue 6); `ComplianceOverrideCreate` accepts `override_result=null` and `notes=null` for clearing semantics (Issue 3); the schema rejects an invalid `override_result` value and an empty `reviewer`; `ComplianceOverrideResponse` defaults `identity_verified=False` and carries `REVIEW_IDENTITY_WARNING` (Issue 7). Plus a direct `python -c "import …"` smoke of all touched modules — `imports OK`. The SpecCheck preservation-key swap (Issue 3b) is NOT exercised here because it needs real DB tables; it is covered by code comment + the fact that no existing Task 7 test sets `ComplianceCheck.reviewed_by`. |
| 22 Nov | Task 8 post-review follow-ups I/II/III — `pytest tests/test_risk_eligibility.py tests/test_compliance_override_property.py tests/test_task8_review_cleanup.py -v` | **21 passed, 1 warning, 0.23 s.** All 13 prior DB-free tests still green. 8 new tests: `test_identity_verified_is_shared_and_false` and `test_both_endpoints_reference_the_same_identity_constant` (Issue I); `test_review_post_openapi_advertises_201_and_200` reads `app.openapi()["paths"][...]["post"]["responses"]` and asserts both 200 and 201 carry the `ReviewCreateResponse` schema (Issue II); 5 tests on `model_fields_set` membership for `notes`, covering explicit-null in constructor, absent in constructor, text value, explicit-null parsed from JSON dict, absent from JSON dict (Issue III). The end-to-end "unset preserves existing DB row notes" path still requires the migration and is deferred. |
| 22 Nov | Task 8 — full backend suite | **NOT RUN.** Blocked by migration `20261122_0006` not being applied: the `ComplianceCheck` model now carries `override_result` and `override_reason`, so SQLAlchemy `select(ComplianceCheck)` statements raise `UndefinedColumn` until the migration lands. User action required: `alembic upgrade head`, then `pytest -v`. The 5 Issue K tests above do not hit the DB and so ran successfully regardless. |
| 22 Nov | Task 8 — after migration `20261122_0006` applied, full `pytest -v` | **109 passed, 0 failed, 2 warnings.** Pre-Task-8 (88) + Task 8 DB-free (21) unit tests re-run against the new schema. No regressions. |
| 22 Nov | Task 8 — integration tests (`pytest tests/test_task8_integration.py -v`) | **14 passed, 1 warning, 1.32 s.** Direct-ORM scenario builder + real HTTP calls. Covers: `test_approve_eligible_supplier_returns_201`, `test_approve_ineligible_supplier_returns_409` (G1, 409 with `code=ineligible_supplier`), `test_approve_pending_supplier_returns_409` (G1, `code=pending_eligibility`), `test_reject_ineligible_supplier_succeeds` (rejection in any state), `test_second_review_supersedes_with_200_and_snapshot` (G5, 201 then 200, `supersedes_previous_decision=true`, `superseded_snapshots[0]` carries decision/rationale/snapshots/`superseded_at`), `test_override_notes_preserved_when_omitted` and `test_override_notes_cleared_on_explicit_null` (G2 — Pydantic `model_fields_set` behaviour verified at the HTTP layer with DB assertions), `test_speccheck_rerun_preserves_active_override` and `test_speccheck_rerun_after_cleared_override_refreshes_automated_columns` (G7 — `rows_preserved_reviewed=1, rows_updated=0` for active override; `rows_updated=1, rows_preserved_reviewed=0` and `result` refreshed from `non_compliant` to `compliant` for cleared override), `test_riskgraph_returns_shape_and_disclaimer` + `test_riskgraph_ineligible_carries_evidence_refs` (G6 — disclaimer present, all six risk-category keys present, gate entries carry `compliance_check_id`/`boq_item_id`/`quote_item_id`/`automated_result`/`effective_result`), `test_decisiontrace_weights_are_the_documented_split` (G3 — exact 0.35/0.30/0.15/0.10/0.10 weights summing to 1.00, weighted score 100.00 when all inputs equal), `test_decisiontrace_cross_supplier_currency_mismatch_is_uncomputable` (G3 — `cost_basis='uncomputable'`, both supplier `cost.value` and `weighted_score` are None, currencies list present), `test_decisiontrace_missing_lead_time_makes_weighted_none` (G3 — missing delivery blocks only that supplier's weighted total, healthy peer still scoreable, `incomputable_reasons` contains `missing:delivery`). Concurrency / advisory-lock behaviour **not covered** — infrastructure limitation; still code-inspection only. |
| 22 Nov | Task 8 — full backend suite after integration tests | **123 passed, 0 failed, 2 warnings, 13.16 s.** 109 prior + 14 new integration = 123. Two warnings: StarletteDeprecationWarning for `httpx` in `fastapi.testclient` (harmless, upstream); `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation in `backend/app/api/documents.py:53` (pre-existing; will update when Starlette is pinned higher). |
| 22 Nov | Task 9 Slice 1 — backend `pytest tests/test_documents.py -v` | **9 passed, 2 warnings, 0.68 s.** 3 new tests for `GET /projects/{id}/documents`: `test_list_project_documents_returns_project_scoped_rows` (two docs in-scope + one in another project, assertion that `storage_ref` is NOT in the response body), `test_list_project_documents_empty_list_for_project_without_docs` (200 + `[]`), `test_list_project_documents_nonexistent_project_returns_404`. Pre-existing 6 upload tests still green. |
| 22 Nov | Task 9 Slice 1 — full backend suite | **126 passed, 0 failed, 2 warnings, 10.68 s.** 123 prior + 3 new = 126. Same two pre-existing warnings as before; nothing new. |
| 22 Nov | Task 9 Slice 1 — frontend `npx vitest run src/pages/ProjectDetail.test.tsx` | **6 passed, 581 ms.** `render project header + document list`, `empty state`, `backend error surfaces`, `project id not found`, `upload form validates (no file)`, `upload success invalidates listing`. `vi.spyOn(globalThis, "fetch")` routes per-call; no MSW dep introduced. |
| 22 Nov | Task 9 Slice 1 — full frontend suite `npx vitest run` | **10 passed, 657 ms.** 2 pre-existing (`EmptyState`, `MetricCard`) + 6 new ProjectDetail + 2 unchanged = 10. |
| 22 Nov | Task 9 Slice 2 — backend `pytest tests/test_project_items.py -v` | **6 passed, 1 warning, 0.50 s.** Two new read-only endpoints covered: `GET /projects/{id}/boq-items` (scope + line_no ordering, empty project, 404) and `GET /projects/{id}/quote-items` (supplier name joined when linked; `supplier_id`/`supplier_name` both `null` when quote wasn't linked; empty project; 404). One initial failure on Decimal serialisation (`"10"` vs `"10.0000"` because `Numeric(14,4)` emits four decimals) — fixed the assertion, no production change. |
| 22 Nov | Task 9 Slice 2 — full backend suite | **132 passed, 0 failed, 2 warnings, 10.32 s.** 126 prior + 6 new = 132. Same two pre-existing warnings. |
| 22 Nov | Task 9 Slice 2 — frontend `npx vitest run src/pages/ProjectDetail.matching.test.tsx` | **9 passed, 793 ms.** `renders BOQ and quotation items grouped by supplier`, `disclaimer + 3-decimal score on suggested`, `suggested/confirmed/rejected pills + disabled current action`, `unit + quantity mismatch flags render`, `reviewer name required before confirm/reject`, `confirms a suggested match and invalidates the list`, `rejects a suggested match`, `backend error on matches endpoint surfaces`, `empty-state when no matches`. Two test iterations: initial failure on `getByText` duplicates (same string appears in two sections) fixed with `getAllByText`; initial React key-collision warning on three-status fixture fixed by giving each variant a unique id. |
| 22 Nov | Task 9 Slice 2 — full frontend suite `npx vitest run` | **19 passed, 1.81 s.** 10 prior + 9 new matching = 19. |
| 22 Nov | Task 9 Slice 3 — backend `pytest tests/test_speccheck.py tests/test_task8_integration.py -q` (regression check after schema additive edit) | **28 passed, 1 warning, 3.23 s.** Confirms the new `override_result` / `override_reason` / `effective_result` fields on `ComplianceCheckRead` do not break Task 7 or Task 8 tests. |
| 22 Nov | Task 9 Slice 3 — full backend suite | **132 passed, 0 failed, 2 warnings, 11.66 s.** No new backend tests this slice; the schema edit is purely additive. |
| 22 Nov | Task 9 Slice 3 — frontend `npx vitest run src/pages/ProjectDetail.speccheck.test.tsx` | **10 passed, 1.17 s.** Covers three-state pills (compliant / non_compliant / unknown), unknown-never-compliant invariant, automated-vs-overridden split (`AUTO:` banner preserves original `result`), EvidenceLink built from `required_source_ref` + `quoted_source_ref`, reviewer-required gate on Save, override save round-trip, override clear round-trip, run-SpecCheck refresh preserving overrides, error surface, empty-state. |
| 22 Nov | Task 9 Slice 3 — full frontend suite `npx vitest run` | **29 passed, 3.82 s.** 19 prior + 10 new SpecCheck = 29. |
| 22 Nov | Task 9 Slice 4 — backend `pytest tests/test_anomaly_peer_stats.py -v` | **4 passed, 1 warning, 0.53 s.** Covers peer-median across same-currency-same-unit peers, exclusion of EUR + coil, `unit_mismatch` match exclusion, and provisional-flag peer widening to suggested peers. One initial fail on Decimal scale ("300" vs "300.0000") — switched to `Decimal` equality, no production code change. |
| 22 Nov | Task 9 Slice 4 — backend regression `pytest tests/test_anomaly.py -q` | **16 passed, 1 warning, 3.46 s.** Confirms Task 7 anomaly suite is unaffected by the four new response fields. |
| 22 Nov | Task 9 Slice 4 — full backend suite `pytest` | **136 passed, 0 failed, 2 warnings, 10.61 s.** 132 prior + 4 new = 136. Same two pre-existing warnings. |
| 22 Nov | Task 9 Slice 4 — frontend `npx vitest run src/pages/ProjectDetail.slice4.test.tsx` | **6 passed, 931 ms.** RiskGraph eligibility + gate reasons + evidence labels; RiskGraph error surface; DecisionTrace weights 0.35/0.30/0.15/0.10/0.10 + `cost_basis` + scoreable vs not-scoreable row rendering; Anomaly flagged price + peer median + "insufficient peers" honesty; disposition to reviewed_ok preserves original finding; reviewer-required gate on disposition. |
| 22 Nov | Task 9 Slice 4 — frontend `npx vitest run src/pages/Review.test.tsx` | **8 passed, 1.87 s.** Empty-projects state; projects API error; eligibility pill + score strip rendering; approved decision 201 round-trip; 409 `ineligible_supplier` with gate detail; 409 `pending_eligibility` with pending detail; current decision + superseded history panel; refuses submit without reviewer/rationale. |
| 22 Nov | Task 9 Slice 4 — full frontend suite `npx vitest run` | **43 passed, 7.95 s.** 29 prior + 6 slice-4 ProjectDetail + 8 Review = 43. |
| — | **Frontend `npm run test` / `npm run build` / `npm run dev`** | **Never executed on this machine.** |
| — | **Playwright end-to-end** | Not scaffolded. Planned 29 Nov. |

### 🟡 `backend/.env.example` populated (2026-11-25)

The committed template at [backend/.env.example](../backend/.env.example) was an empty file; now contains every env var the backend reads, with safe placeholders and brief inline comments:

- `APP_ENV`, `APP_HOST`, `APP_PORT`
- `DATABASE_URL` (psycopg 3 URL shape)
- `PROCUREAI_USER_{1..5}_USERNAME` / `_PASSWORD` (five judge slots; placeholder usernames, `change-me-please-N` passwords)
- `PROCUREAI_SESSION_SECRET` (placeholder, with the `python -c "import secrets; …"` generator one-liner inline), `PROCUREAI_SESSION_TTL_SECONDS` (28800 default)
- `ALLOWED_ORIGINS` (local dev Vite URLs; production-swap note inline)
- `STORAGE_ROOT` (empty default; mount-path note for persistent-disk deploys)

**Focused validation (2026-11-25)** — parsed the file with a regex, compared keys against `app.config.Settings.model_fields`:
- declared settings fields: **18**
- keys present in `.env.example`: **18**
- missing: `[]`; extras: `[]`
- password + session-secret placeholder guard: **PASS** (no real secrets).

Not claimed: no runtime "boot the app with this file and confirm the cookie flow" check. The validation is key-parity + placeholder-only. `backend/.env` was not read, not modified.

### 🟢 Projects list — Action column (Edit + Delete) (`automated-tested` 2026-11-26)

Adds an Action column to the Projects table with per-row **Edit** and **Delete** flows.

**Backend:**
- [backend/app/schemas/project.py](../backend/app/schemas/project.py) — new `ProjectUpdate` (status required, description optional, min/max unchanged).
- [backend/app/api/projects.py](../backend/app/api/projects.py) — `PUT /projects/{id}` (full update) + `DELETE /projects/{id}` with a **dependency guard**: counts rows in `document`, `boq_item`, `quote_item`, `item_match`, `compliance_check`, `anomaly_flag`, `review` for the project; if any count is non-zero, refuses with **HTTP 409 `project_has_dependent_data`** and returns `dependent_counts` in the detail body. Only truly empty projects can be hard-deleted. Rationale: every child table declares `ondelete=CASCADE` at the DB layer and `Project.documents` has `cascade="all, delete-orphan"` at the ORM layer, so an unguarded delete would silently wipe documents (including on-disk files via orphaned storage_refs), parsed items, matches, SpecCheck, anomaly flags, and reviewer decisions. The Edit flow still allows retiring a project via `status=archived`.
- [backend/app/main.py](../backend/app/main.py) — CORS `allow_methods` adds `PUT`.
- [backend/tests/test_projects.py](../backend/tests/test_projects.py) — 7 new tests: update happy path / 404 / 401; delete-empty 204 / delete-with-documents 409 / 404 / 401.

**Frontend:**
- [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) — `ProjectUpdate` type + `updateProject(id, payload)` (PUT) + `deleteProject(id)` (DELETE). Both inherit the existing CSRF + session handling.
- [frontend/src/pages/Projects.tsx](../frontend/src/pages/Projects.tsx) — Action column with per-row Edit + Delete buttons; `EditProjectDialog` pre-populated from the row (name / description / status) and saves via React Query mutation; `DeleteProjectDialog` names the project in bold and surfaces the 409 `dependent_counts` back to the reviewer with a pointer to Archive-instead. On success the mutation invalidates the `["projects"]` query and emits a toast-style event handled by `RowActionFeedback`. Esc + backdrop close both dialogs. Design system reused — `Panel`, `PanelHeader`, `PanelBody`, `Button`, `Field`, `InlineError`, `InlineSuccess`.
- [frontend/src/pages/Projects.actions.test.tsx](../frontend/src/pages/Projects.actions.test.tsx) — 6 new tests: Edit happy path (pre-population + save + list refresh + feedback) + Edit error; Delete happy path + Cancel + 409 dependent-data message + 401 handling.

**Security + auth:** both routes stay under `include_router(..., dependencies=[Depends(require_session)])` at [backend/app/main.py:117](../backend/app/main.py:117); both POST/PUT/DELETE requests pass through CSRF middleware. Unauthorised `PUT` / `DELETE` → 401 (covered by the two `*_requires_auth` tests).

**Tests + results (2026-11-26):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_projects.py -q` → **12 passed, 1.30 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **270 passed, 1 pre-existing warning, 21.04 s** (was 263; +7; zero regressions).
- `cd frontend && node_modules/.bin/vitest run src/pages/Projects.actions.test.tsx` → **6 passed, 1.27 s**.
- `cd frontend && npm test` → **86 passed / 86 across 15 test files, 14.97 s** (was 80; +6).
- `cd frontend && npm run build` → **exit 0**, `✓ 1659 modules transformed, built in 8.20 s`. Output: `dist/assets/index-*.js 455.22 kB (gz 133.54 kB)` (was 449 kB / 132 kB; +6 kB from the two dialogs).

**Not performed:** no production browser round-trip against the live Vercel ↔ Render pair this turn. No live project was modified or deleted (the task's "do not modify existing production project data" rule honoured — only automated tests exercised the code paths against a transient test DB). Archive-via-Edit was NOT exercised against live data either.

**Rules respected:** no new dependency, no migration, no `.env` change, no server start, no Git operation.

### 🟢 Production deployment — manual verification (`manually-tested` 2026-11-26)

First production deployment is **LIVE** on the commit that carries the cross-origin CSRF fix.

**Deployment coordinates:**
- Backend: Render — `https://procureai-nx5e.onrender.com`, status **Live** for commit **`e2682e5`**.
- Frontend: Vercel — `https://procureai-neon.vercel.app`, Vite build served through Vercel's static host with `frontend/vercel.json` SPA rewrite.
- Database: Neon (pooled Postgres connection string in Render env).

**Manual browser verification performed in a real session on 2026-11-26** (each item observed in Chrome DevTools or on-screen — not scripted):

| # | Check | Observed result |
|---|---|---|
| 1 | `GET /health` on the Render URL | `{"status":"ok","app_env":"production"}` — confirms `APP_ENV=production` is set and the service is reachable. |
| 2 | `GET /health/db` on the Render URL | `{"status":"ok","database":"ok"}` — confirms `DATABASE_URL` reaches Neon without leaking the DB name. |
| 3 | Vercel login flow | Credentials accepted; redirect to `/dashboard` completed. |
| 4 | Project creation after login | Smoke-test project `Deployment Smoke Test` created, assigned id **`62d5c60b`**. Confirms cross-origin CSRF fix is in effect in production (the pre-fix 403 would block this). |
| 5 | Ctrl+R (hard refresh) on `/dashboard` | Session survived refresh; the new project was still listed. Confirms `AuthGate` → `/auth/me` restores both identity and in-memory CSRF token on page reload. |
| 6 | Logout | Returned to the login page with session cookies cleared (Render-origin cookies removed per browser cookie inspector). |
| 7 | Direct navigation to `/projects` after logout | Redirected to `/login` — confirms the gated router + 401 → redirect chain is intact in production. |

These are the ONLY checks performed on the live deployment this turn. Scope stays narrow by design.

**Clear distinction from automated results** (unchanged by this entry):
- Backend automated-tested baseline: **263 passed, 0 failed** (`pytest -q`, 1 pre-existing Starlette warning). Does NOT run against the live DB or cross-origin cookies.
- Frontend automated-tested baseline: **80 passed, 0 failed** (`vitest run`). Does NOT exercise the Vercel ↔ Render pair.
- Production build: `vite build` → `449 kB JS / 132 kB gz`. Does NOT exercise runtime behaviour.
- The manual checks above are evidence of the live stack's behaviour in a single browser session — nothing more.

**NOT performed, NOT claimed:**
- No security audit, no penetration test.
- No full product E2E (matching, SpecCheck, Anomaly, RiskGraph, DecisionTrace, BidLevel, Review & Approval, Evidence Viewer) exercised against the live backend. Only the auth + project-create smoke path was walked.
- No cross-browser check (Firefox, Safari) — Chrome only.
- No stress / load test, no cold-start-timing characterisation.
- No verification of document upload, extract, parse, or the 410 ephemeral-storage failure mode on the live stack.
- No deployed MCP client attached — MCP remains local-only.

**Known limitations surviving this deployment** (not regressions — explicit scope decisions):
- **Render Free ephemeral file storage**: container filesystem is wiped on every cold start / redeploy. `Document` rows and all derived data (BOQ/quote items, matches, SpecCheck rows, review decisions) survive in Neon; raw uploaded PDFs do not. The Evidence Viewer, Extract, and Parse endpoints return HTTP 410 `file_missing_after_restart` so the UI can prompt a re-upload. Fix path (Option 1 or 2 in the earlier storage-persistence slice) not taken for V1.
- **No login rate limiting**: `/auth/login` is unthrottled against credential stuffing. Operational mitigation only — the Render URL is unlisted during the demo window. Server-side rate limiting is a post-V1 item.
- **Shared-credential model**: five numbered accounts, no per-user audit trail beyond the stored `reviewer` column; `identity_verified=true` means "a valid signed session wrote this", not "person X approved".
- **Session is stateless**: a stolen cookie is valid until TTL (default 8 h). Revocation = rotate `PROCUREAI_SESSION_SECRET`, which invalidates every active session at once.
- **No HSTS / CSP headers** emitted by the app — TLS terminates at the ingress; browser security relies on Render / Vercel defaults.
- **`pip-audit` output is a point-in-time snapshot** (2026-11-25, clean). Advisory DB coverage is not exhaustive; a vulnerability indexed tomorrow is invisible today.
- **npm dev-toolchain findings** (7, all in `vitest`/`vite@5.4.21`/`esbuild`/`tinypool`/`@vitest/ui`): unchanged. Not shipped in the production bundle; developer-workstation risk only.

**Scope boundaries respected:** code / tests / dependencies / migrations / `.env` / deployment settings untouched this turn. Doc-only update.

### 🟢 Cross-origin CSRF fix — body-delivered token + header-only validation (2026-11-26)

**Production symptom**: `POST /projects` on `procureai-neon.vercel.app → procureai-nx5e.onrender.com` returned `403 csrf_token_invalid` while `GET /projects` succeeded. Root cause: the Vercel-origin JS cannot read the `procureai_csrf` cookie set by the Render origin (same-origin policy for `document.cookie`), so the frontend could not mirror it into `X-CSRF-Token`. The browser still sent the cookie automatically on the cross-site request, so the backend saw cookie-present + header-empty and rejected.

**Fix**: deliver the CSRF token through the auth response body instead of relying on client-side cookie reads.

**Backend changes:**
- [backend/app/auth.py](../backend/app/auth.py) — renamed `_csrf_token_for` → `csrf_token_for` (public). `set_auth_cookies` now returns the CSRF token. CSRF middleware validates the header against `csrf_token_for(secret, user.nonce)` only — cookie match no longer required. Cookie is still set so same-origin dev clients (TestClient, `localhost:5173` via Vite proxy) keep working unchanged.
- [backend/app/api/auth.py](../backend/app/api/auth.py) — `POST /auth/login` now returns **200** with `LoginResponse(csrf_token=...)` instead of 204. `GET /auth/me` adds `csrf_token` to `WhoAmIResponse`. Session cookies and secret handling unchanged.

**Frontend changes** ([frontend/src/lib/api.ts](../frontend/src/lib/api.ts)):
- Module-level in-memory `csrfToken`; new `setCsrfToken` / `getCsrfToken` exports.
- `login()` captures `csrf_token` from the 200 response body and stores it.
- `whoami()` captures it on every call so `AuthGate`'s mount-time probe restores the token after a refresh.
- `logout()` clears it in a `try/finally`.
- `apiRequest` attaches `X-CSRF-Token` from in-memory first, cookie-fallback second (keeps dev tests working).
- A protected 401 clears the in-memory token before dispatching `SESSION_EXPIRED_EVENT`. `/auth/*` 401s do not (so the first-load `/auth/me` probe doesn't wipe a token that isn't there anyway).

**Security preservation:**
- Token is still an HMAC-SHA256 of `"csrf:" + session_nonce` with `PROCUREAI_SESSION_SECRET` — identical to before.
- Validation still requires a valid session (checked earlier in middleware).
- CORS allow-headers, allow-credentials, cookie attributes, exact-origin match: unchanged.
- No new attack surface — the header validation on the server was already the authoritative check; the cookie was redundant transport.

**Backward compatibility:**
- Same-origin dev client (`_CsrfTestClient` in conftest + `localhost:5173` via Vite's proxy) continues to read the CSRF cookie from `document.cookie` and mirror it; the cookie-fallback branch in `apiRequest` plus unchanged cookie-setting on the server means **zero change** to the dev experience.
- Tests that previously asserted `/auth/login → 204` are updated to expect `200 + {csrf_token}`.

**Tests + results (2026-11-26):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_auth.py -q` → **44 passed, 1.52 s** (was 37; +6 cross-origin + 1 whoami-token test; 2 existing login-status assertions updated 204 → 200).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **263 passed, 1 pre-existing warning, 20.72 s** (was 257, zero regressions).
- `cd frontend && node_modules/.bin/vitest run` → **80 passed / 80 across 14 test files, 26.33 s** (was 73, +7 across `src/lib/api.csrf.test.ts`, plus `Login.test.tsx` and `AuthGate.test.tsx` updated to assert token capture).
- `cd frontend && npm run build` → **exit 0**, `✓ 1659 modules transformed, built in 7.08 s`, `dist/assets/index-*.js 449.33 kB (gz 132.28 kB)`.

**NOT verified this turn:** live production. The fix is not claimed as working against `procureai-neon.vercel.app` → `procureai-nx5e.onrender.com` until the next deploy and a manual browser round-trip on **create project** + **run matching** + **submit review** + **submit SpecCheck override**.

**Scope boundaries respected:** no dependency changes, no migrations, no `.env` or deployment-env change, no server start, no Git operation. CSRF protection not weakened — HMAC token still required.

### 🟢 Vercel SPA deep-link fix — `frontend/vercel.json` (2026-11-26)

Production issue observed by user: `https://procureai-neon.vercel.app` loads correctly, in-app navigation works, but a direct open or refresh of `https://procureai-neon.vercel.app/dashboard` returns Vercel's static 404 page. Same would affect every non-root route.

**Root cause**: React Router uses `BrowserRouter` ([frontend/src/main.tsx:3](../frontend/src/main.tsx:3)) so routes are real paths, but the repo had **no `vercel.json`** — Vercel's static host looked for a `/dashboard` file in `dist/`, didn't find one, returned 404 before the SPA could boot.

**Fix**: [frontend/vercel.json](../frontend/vercel.json) with a single catch-all rewrite:

```json
{ "rewrites": [ { "source": "/(.*)", "destination": "/index.html" } ] }
```

Hashed `dist/assets/*` filenames still resolve against the real filesystem first — Vercel only rewrites when no file matches. Unknown in-app paths continue to render the React `NotFound` component via the `<Route path="*">` catch in [frontend/src/routes.tsx:32](../frontend/src/routes.tsx:32).

**Verification this turn:**
- JSON parse check (`node -e "JSON.parse(...)"`) → `json valid`.
- `cd frontend; npm run build` → **exit 0**, `✓ 1659 modules transformed, built in 5.94 s`. Output: `dist/index.html 0.88 kB (0.46 kB gz) · dist/assets/index-*.css 27.55 kB (6.30 kB gz) · dist/assets/index-*.js 449.13 kB (132.20 kB gz)` — identical byte sizes to the pre-fix build, confirming the config file does not change bundling.

**Explicit scope boundaries respected:**
- No React Router / AuthGate / API / auth / Render / Neon code touched.
- No dependency installed, upgraded, downgraded, or removed.
- No server started, no Git operation.

**NOT independently verifiable from the repo:** whether the Vercel project's Root Directory is set to `frontend` (no `.vercel/project.json` committed). File placed under `frontend/` on the strength of the user's stated configuration. If Root Directory is actually the repo root, the file needs to move up one level to `./vercel.json` with identical content.

### 🟢 Frontend — pre-existing TypeScript build errors fixed (2026-11-25)

Nine latent `tsc -b` errors across five files were blocking `npm run build`. All were pre-existing (pre-dating this week's audit chain). Fixed with the smallest typed changes; no `any`, no `@ts-ignore`, no strict-setting relaxation, no dependency change.

**Files changed:**
- [frontend/src/pages/Projects.tsx](../frontend/src/pages/Projects.tsx) — `Th` and `Td` now typed as `React.ThHTMLAttributes<HTMLTableCellElement>` / `React.TdHTMLAttributes<HTMLTableCellElement>` and spread `...rest` onto the underlying `<th>` / `<td>`. Fixes the 5 `title=` / `colSpan=` TS2322 errors across ProjectDetail.tsx and Suppliers.tsx. Also preserves the `title` attribute's native tooltip accessibility on truncated cells.
- [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx) — removed unused `type EligibilityStatus` import (line 64). No runtime reference to it in the module.
- [frontend/src/pages/ProjectDetail.bidlevel.test.tsx](../frontend/src/pages/ProjectDetail.bidlevel.test.tsx) — renamed `supplierId` → `_supplierId` on the `landedCell` helper (fixture only; matches TypeScript's intentional-unused convention under `noUnusedParameters`).
- [frontend/src/pages/ProjectDetail.speccheck.test.tsx](../frontend/src/pages/ProjectDetail.speccheck.test.tsx) — removed the redundant `id: partial.id` line in `mkCheck`; `...partial` at the end already carries `id`. TS2783 duplicate-key gone.
- [frontend/vite.config.ts](../frontend/vite.config.ts) — now imports `defineConfig` from `"vite"` and declares ONLY vite config. The `test` block moved out so vite's `Plugin<any>` type (from the direct `vite@6.4.6` install) is not mixed with vitest's vendored `vite@5.4.21` `Plugin<any>` type.
- [frontend/vitest.config.ts](../frontend/vitest.config.ts) — **new file**. Uses `defineConfig` from `"vitest/config"` and declares no vite plugins (vitest 2.x's jsdom runner relies on esbuild's built-in JSX transform; `@vitejs/plugin-react` provides HMR/fast-refresh which is a no-op in the test runtime; tailwindcss does nothing in jsdom). `resolve.alias` mirrors vite.config.ts so test code's `@/...` imports still resolve.
- [frontend/tsconfig.node.json](../frontend/tsconfig.node.json) — `include` extended to cover `vitest.config.ts` so `tsc -b` type-checks both config files.

**Commands + results:**
- `cd frontend; npm run build` → **exit 0**. `tsc -b` clean, then `vite v6.4.6 building for production... 1659 modules transformed, built in 4.99 s`. Output: `dist/index.html 0.88 kB (0.46 kB gz) · dist/assets/index-*.css 27.55 kB (6.30 kB gz) · dist/assets/index-*.js 449.13 kB (132.20 kB gz)`.
- `cd frontend; npm test` → **exit 0**. 13 test files, **73/73 passed**, 14.75 s.
- No new warnings emitted in either run.

**Design notes:**
- `Td` / `Th` are editorial-table primitives used across every list view (Projects, Suppliers, Items, Matches, SpecCheck, BidLevel, Review). Widening their types to accept native HTML attrs fixes all the strict-type complaints without changing their class-name signature or visual output. `title=` was already being passed at call sites for tooltip accessibility on truncated cells — this task preserves that behaviour.
- Splitting vitest into its own config file is the canonical vitest-2.x workaround when a project has a second vite copy installed (as a transitive); it keeps vite's and vitest's type graphs independent at compile time while both sharing the same path aliases.

**Explicit scope boundaries respected:**
- No dependency installed, upgraded, downgraded, or removed. `package.json` / `package-lock.json` unchanged by this task.
- No compiler-strict setting relaxed. `tsconfig.app.json` and `tsconfig.json` untouched. `tsconfig.node.json` edit is `include`-only.
- No application business logic, authentication, backend, migration, `.env`, or demo-data change.
- No server start, no Git operation.

### 🟡 Frontend — narrow `@vitest/ui` mitigation (partial, 2026-11-25)

Scope: remove the project-declared launcher for the vitest UI server as a **narrow** mitigation for advisory **GHSA-5xrq-8626-4rwp** (CVSS 9.8 — "when Vitest UI server is listening, arbitrary file can be read and executed"). **This slice does NOT fix the advisory; it narrows the documented attack-launcher surface only.** The vulnerable package is still installed.

**Files changed this task:**
- [frontend/package.json](../frontend/package.json) — two edits: removed `"test:ui": "vitest --ui"` from `scripts`; removed `"@vitest/ui": "^2.1.6"` from `devDependencies`.
- [frontend/package-lock.json](../frontend/package-lock.json) — updated by `npm install` (`up to date, audited 331 packages` — down from 444).

**Commands + exact results (2026-11-25):**
- `cd frontend; npm install` → **exit 0**, `up to date, audited 331 packages in 20s`, 7 vulnerabilities still reported.
- `cd frontend; npm test` → **exit 0**, 13 test files, **73/73 passed**, 20.91 s.
- `cd frontend; npm run build` → **exit 1**. `tsc -b` fails on **9 pre-existing TypeScript errors** across `src/pages/ProjectDetail.bidlevel.test.tsx`, `src/pages/ProjectDetail.speccheck.test.tsx`, `src/pages/ProjectDetail.tsx`, `src/pages/Suppliers.tsx`, and `vite.config.ts` (unused imports, duplicate object key, `title`/`colSpan` prop mismatch on a wrapper component, `test` key missing from the UserConfig type). **None are introduced by this task; all pre-existed.** Left for a separate TypeScript-hygiene task per the "do not improvise" rule.
- `cd frontend; npm audit` → **exit 1 (findings)**, **7 vulnerabilities (3 moderate, 1 high, 3 critical)** — identical to the pre-task count.
- `cd frontend; npm ls @vitest/ui` → `@vitest/ui@2.1.9` is still installed as a child of `vitest@2.1.9`.

**Declaration type uncovered in `node_modules/vitest/package.json`:**
```
"peerDependencies":       { ..., "@vitest/ui": "2.1.9" },
"peerDependenciesMeta":   { ..., "@vitest/ui": { "optional": true } }
```
i.e. `@vitest/ui` is declared as an **optional peer dependency** of `vitest@2.1.9`. npm 7+ auto-installs peer dependencies even when `optional: true` (the flag only suppresses the install-failure path, not the install path). Suppressing the install without upgrading vitest would require either `overrides` (ruled out this task) or install-flag changes applied consistently across all installs.

**Explicitly NOT claimed:** The critical advisory GHSA-5xrq-8626-4rwp is NOT fixed. The vulnerable code remains at `node_modules/@vitest/ui/` and can still be reached by `npx vitest --ui`. What this task did close:
- The `npm run test:ui` convenience launcher is gone.
- `@vitest/ui` is no longer a direct declared devDependency in `package.json`.
- A developer reading `package.json` would not see a UI runner being advertised.

**Follow-ups still open after this task:**
- Full vitest 5 migration (closes all 7 frontend findings including this critical one).
- Pre-existing TypeScript build failures (9 errors, listed above) — need their own PR before the `npm run build` command can go green on the deploy toolchain.

### 🟢 pytest 9.0.3 — security update (2026-11-25)

Closes advisory `PYSEC-2026-1845` (reported by `pip_audit -r requirements.txt` on 2026-11-24). Pytest is a development/test tool only — not shipped in the production bundle — so the pre-upgrade runtime surface was already unaffected.

**Commands + exact results:**
- `./.venv/Scripts/python.exe -m pip install "pytest==9.0.3"` → `Successfully installed pytest-9.0.3` (uninstalled prior `8.4.2`). No other package touched (`colorama`, `iniconfig`, `packaging`, `pluggy`, `pygments` already satisfied, no new transitive installs).
- `./.venv/Scripts/python.exe -m pytest --version` → **`pytest 9.0.3`**.
- `./.venv/Scripts/python.exe -m pytest -q -W default::DeprecationWarning -W default::PendingDeprecationWarning` → **257 passed, 1 warning in 21.45 s**. The one warning is the pre-existing `StarletteDeprecationWarning` from [backend/app/api/documents.py:71](../backend/app/api/documents.py:71) (`HTTP_413_REQUEST_ENTITY_TOO_LARGE` renamed in Starlette). No new pytest-9 deprecation warnings surfaced.
- `./.venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit code `0`.

**Files changed this task:**
- [backend/requirements.txt](../backend/requirements.txt) — one line: `pytest>=8.0,<9.0` → `pytest>=9.0.3,<10.0`.
- [docs/PROJECT_STATUS.md](../docs/PROJECT_STATUS.md) — this entry + top banner.

**Honest distinction between successful tests and a clean audit:**
- "Test suite passed under pytest 9.0.3" — **confirmed** by the exact run above (same 257 count, same lone pre-existing warning, no new failures).
- "No known vulnerabilities in the declared backend dependency set" — **confirmed by `pip-audit` against `requirements.txt`** on 2026-11-25. This is the PyPI advisory DB's view; absence of a finding is not proof of absence of a vulnerability (CVE-DB coverage is incomplete, 0-days exist). The frontend `npm audit` findings (7 dev-toolchain-only) are unchanged and still open.

**Not in scope this task:** Starlette deprecation fix (still open, [backend/app/api/documents.py:71](../backend/app/api/documents.py:71)); no other package upgraded; `backend/.env`, application code, tests, and migrations untouched.

### 🟡 Dependency security audit (`automated-check` 2026-11-24, partial)

**Backend:**
- `python-multipart` — **installed version in `.venv`: 0.0.34**. Declared range in [backend/requirements.txt](../backend/requirements.txt) is now **`>=0.0.18,<1.0`** (previously `>=0.0.9,<1.0`). CVE-2024-53981 (DoS via malformed `multipart/form-data`) is patched in `0.0.18`; the live install is past that floor and the declared minimum now matches the patched version, so a fresh `pip install -r requirements.txt` on a new runtime cannot resolve to a vulnerable version. No code change required for this bump.
- `pip-audit` was **NOT run** this turn — it is not installed in `.venv` and our rules forbid installing dependencies. The rest of the backend set (`fastapi 0.165.0`, `starlette 1.10.0`, `uvicorn 0.54.0`, `pydantic 2.14.4`, `sqlalchemy 2.1.9`, `psycopg 3.3.9`, `pymupdf 1.28.2`, `scikit-learn 1.9.1`, `mcp 2.3.0`, transitive `anyio 4.16.0`, `h11 0.16.0`, `httpx 0.28.1`) has NOT been CVE-swept this turn. **Backend dependencies are not fully CVE-audited.** Running `pip-audit` once before image build is the single-biggest open gap on the backend security surface.

**Frontend:**
- `npm audit` reported **7 findings (3 moderate, 1 high, 3 critical)**, all rooted in the test/dev toolchain: `vitest 2.1.9`, its vendored `vite 5.4.21`, `esbuild 0.21.5` (vendored under that vite), `tinypool 1.1.1` (via vitest), `vite-node 2.1.9`, `@vitest/ui 2.1.9`.
- According to the same audit output, the production bundler path is `vite@6.4.6` (direct), which is past every listed vite advisory range. **The findings are not present in the production frontend bundle** per the audit's own `fixAvailable`/version-range data; they apply only when the test runner or dev server runs on a developer workstation.
- `npm audit fix --force` would bump `vitest` from `2.1.9` → `5.1.1` (**breaking major, API renames**) and require test-file adjustments. This upgrade is **deferred post-V1**. No npm commands were run with write intent this turn (`package.json`, `package-lock.json` unchanged).

**Not claimed:** this audit is NOT a complete dependency-security pass. It is accurate for what it inspected (declared vs installed versions on the backend, one explicit backend CVE, and the `npm audit` advisory sweep on the frontend). It explicitly does not cover a programmatic CVE sweep of the backend set.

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
