# ProcureAI 2.0 — Session handoff (2026-11-24)

Durable, self-contained brief for the next session. Written before a context
compaction. Treat this as the primary orientation after `CLAUDE.md`. Specific
history and dated notes live in `docs/PROJECT_STATUS.md` (585+ lines) and
`docs/ROADMAP.md`; this file is the executive summary + the live cursor.

---

## 1 · Purpose

ProcureAI 2.0 is an **evidence-driven procurement decision-support platform**.
It ingests BOQ / RFQ / supplier quotation / datasheet PDFs, parses them into
structured line items, matches BOQ ↔ quote items, runs three-state spec
compliance (SpecCheck), flags price anomalies, aggregates per-supplier risk,
scores suppliers (DecisionTrace) and produces a BOQ × supplier commercial
matrix (BidLevel). Every decision is human-reviewed; nothing auto-approves.
First demo scope: **electrical procurement, 15 BOQ lines, 3 suppliers**.

Non-negotiables (enforced throughout the codebase):
- Evidence-first UI — every value carries a `source_ref` pointer.
- `unknown` ≠ `compliant`. Missing evidence stays unknown.
- No fabricated data — invented suppliers, products or evidence are a bug.
- Humans approve every decision; `review` table is the persistent record.
- Explainable ML — every ML output states the rule or similarity score.
- `Decimal` for all money and quantity math.

---

## 2 · Kaya AI Grand Challenge — Track 03

Source of truth: `docs/KAYA_CHALLENGE.md` (do NOT restate elsewhere; link).
Full gap analysis: `docs/KAYA_GAP_ASSESSMENT.md`.

**North star**: deliver a suite of deep procurement **specialist agents**
callable by Amber (or any orchestrator) via **MCP**. Depth > breadth. Not
building the long-horizon orchestrator itself.

Mandatory requirements per specialist:
- Structured input / output.
- MCP-callable.
- Shared data formats so specialists compose.
- Source evidence on every finding.
- Confidence + honest human-escalation.
- No fabricated vendors, products, or evidence.
- Works on new, unseen inputs.
- Declares AI model, cost, latency per run.
- Reproducible synthetic + public-source datasets (licence-cited).
- Long-running plans, restart recovery, logged tool execution.
- Multimodal / advanced document understanding where applicable.
- Forecasting with ranges when data supports it.

Private / offline deployment requirement: agents execute inside a private
environment, open-weight model served locally, strict-offline test passes,
local-vs-cloud accuracy delta documented, one-command deployment, hardware
documented honestly. **Not yet implemented** — Slice 7 scope.

Architectural decisions confirmed (see KAYA_CHALLENGE §4):
- Single FastMCP process with specialist-specific tools (vs per-agent
  processes) — chosen for simplicity, tested as read-only.
- Shared versioned response envelope (`app/schemas/envelope.py`) for every
  specialist.
- Shared intelligence: deterministic calculations + rules for commercial
  comparisons, mandatory compliance, eligibility; ML for matching / anomaly
  / forecasting; LLMs for interpretation only.

---

## 3 · Tech stack

- **Backend**: Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 + psycopg 3,
  Alembic, PyMuPDF 1.28, scikit-learn 1.9, `mcp` 2.3.0 (official SDK),
  uvicorn. No new dependencies allowed without user approval.
- **Database**: PostgreSQL 18 locally (`procureai` on `localhost`); current
  head is migration `20261122_0006_review.py`. Six slice migrations in place
  (initial → documents → BOQ/quote → item_match → speccheck/anomaly →
  review).
- **Frontend**: React 19 + TypeScript + Vite 6 + Tailwind v4 +
  shadcn-style primitives + TanStack Query v5 + React Router v7. Design
  system: editorial-industrial charcoal-and-copper (Fraunces + IBM Plex
  Sans/Mono). 11 test files, Vitest + @testing-library/react.
- **Storage**: `backend/storage/<uuid>.<ext>`, Git-ignored; 25 MB cap;
  extension allowlist `.pdf .xlsx .xls .csv .docx .doc`.

Important implementation patterns to respect:
- Services take `(db, project_id, ...)`, stage writes on the session, never
  raise `HTTPException`.
- API routers stay thin (route + status mapping), register as
  `include_router(router, dependencies=[Depends(require_session)])`.
- Pydantic schemas are the wire contract — kept distinct from ORM models.
- Three-state outputs enforced at the DB (CHECK constraints) AND the
  schema (`Literal[...]`).
- Pure read services return dataclasses; HTTP routes wrap with Pydantic.
- Decimal end-to-end: `Numeric(14,4)` in DB, Decimal arithmetic in
  services, strings on the wire, no JS float conversion.

---

## 4 · Completed major work (status tiers)

See `docs/PROJECT_STATUS.md` for the full dated history. Tier definitions:
- `implemented` — code written, syntax-checked.
- `automated-tested` — real passing tests exercise the code path.
- `manually-tested` — user ran it in a browser / CLI and confirmed; action
  recorded.
- `independently-verified` — separate audit / benchmark / round-trip
  confirmed.

Latest counts after the five-accounts auth change: **backend 250/0,
frontend 72/0, zero regressions**.

### Tasks 1–8 (backend foundation)
- Database foundation, project/supplier/document CRUD, document
  upload/storage/extract/parse.
- Matching (TF-IDF + cosine, confidence bands, mismatch flags, idempotent
  re-run, transaction-safe).
- Supplier linking on parse-items (normalized-name match, no auto-create).
- SpecCheck (three-state, mandatory flag, provisional separation,
  reviewer overrides preserve original result).
- Anomaly (MAD + Isolation Forest, honest insufficient-peer, human
  disposition preserves original finding).
- RiskGraph + DecisionTrace + review workflow (hard eligibility gate,
  409 on ineligible/pending approval, advisory-lock concurrency,
  supersession preserves history).

All `automated-tested`. The whole chain is **not manually-tested** end-to-end
in a browser.

### Task 9 Slice 1–4 (frontend integration)
- Slice 1 — Project Detail + Document foundation.
- Slice 2 — BOQ / Quotation / Matching UI.
- Slice 3 — SpecCheck surface + reviewer overrides.
- Slice 4 — RiskGraph + DecisionTrace + Anomaly review + Review Queue.

All `automated-tested` only. Slice 4's advisory-lock concurrency remains
code-inspection-only.

### Kaya Slice 5 — MCP + shared envelope
- `backend/app/schemas/envelope.py` (generic Envelope + EvidenceRef +
  UnknownField + ModelInfo + Provenance + ErrorCode).
- `backend/app/mcp/server.py` with three read-only tools
  (`riskgraph.get`, `decisions.scores`, `compliance.checks.list`) wrapping
  existing services.
- `mcp 2.3.0` SDK installed (new dep, approved).
- 26 new backend tests.

`automated-tested`. **No live MCP client attached** (no Inspector / Amber
round-trip).

### BidLevel (commercial comparison matrix)
- `backend/app/services/bidlevel.py` + `backend/app/schemas/bidlevel.py` +
  `GET /projects/{id}/bidlevel`.
- Honest cell tagging: `landed` / `quoted` / `uncomputable` with reason
  codes; null cells for "not quoted"; cross-currency and
  unit/quantity mismatch surface explicitly.
- Reuses private helpers `_line_landed_total` and `_line_quoted_subtotal`
  from DecisionTrace.
- 9 backend + 5 frontend tests.

`automated-tested`.

### PDF Evidence Viewer (Phase 1)
- `GET /projects/{pid}/documents/{did}/content` — project-scoped, 404 on
  mismatch, 415 non-PDF, path-traversal guard.
- Frontend `EvidenceDialog` (blob URL + native iframe PDF viewer, Esc
  close, revokes blob URL on unmount).
- `EvidenceContext` + `EvidenceOrInert` wires every EvidenceLink call site
  in SpecCheck and RiskGraph.

`automated-tested` + `manually-tested` (2026-11-23) in Chrome for BOQ +
Northstar / Volteq / Meridian quotation evidence. **Safari page navigation
unverified.** Only slice promoted to `manually-tested`.

### Collapsible sidebar + project navigation
- `Sidebar.tsx` rewrite: Projects group collapsible, per-project toggles,
  9 section links per project (8 anchors + Review & Approval route jump).
- `ProjectDetail.tsx` wraps each section in `<section id="sec-*">` + a
  scroll-into-view effect on `location.hash`.
- `Review.tsx` reads `?project=<id>` via `useSearchParams`.

`automated-tested`.

### SpecCheck terminology (`trip_type` + `finish` specificity ladders)
- New `specificity_ladder` rule type in `speccheck_rules.py`.
- `trip_type`: `electronic_LSIG` ⊃ `electronic` (bare "electronic" → unknown,
  not non_compliant).
- `finish`: `hot_dip_GI` ⊃ `GI` / `galvanised` (bare "GI" → unknown).
- Fall-through to exact comparator for values outside the ladder.
- Does NOT fix the dataset inconsistency where Meridian line 9's
  structured attribute is `"GI"` while the PDF narrative says "hot-dip
  galvanised" — that's a dataset-authoring fix, flagged for later.

`automated-tested`. Live `xyz` compliance_check rows still carry old
verdicts until the user clicks **Run SpecCheck** again.

### Attribute seeder (xyz live seed, 2026-11-22)
- `seed_project_attributes` (validated + idempotent) + 5 tests.
- Live run against `xyz`: `boq_updated=15 quote_updated=43 warnings=[]`.
- Half-configured slot and duplicate-entry-in-file hard-fail.

### Authentication + authorization — Phase 1 (2026-11-24, five accounts)
- `backend/app/auth.py` (stdlib HMAC-SHA256 session, CSRF double-submit
  bound to session nonce, `require_session` dep, `verify_password`).
- `backend/app/api/auth.py` (`POST /auth/login`, `POST /auth/logout`,
  `GET /auth/me`).
- `backend/app/config.py` — five numbered account slots
  `PROCUREAI_USER_{1..5}_USERNAME` / `_PASSWORD`; retired legacy
  `PROCUREAI_AUTH_*`. `Settings.credentials()` raises on half-configured or
  duplicate-username; called at module scope in `main.py` for fail-fast.
- Every APIRouter protected via
  `app.include_router(..., dependencies=[Depends(require_session)])`.
- `/health` + `/health/db` stay public; `/health/db` no longer discloses
  the DB name.
- `/docs`, `/redoc`, `/openapi.json` disabled when `APP_ENV=production`.
- Reviewer identity derived from the authenticated session in
  `submit_review` and `override_compliance_check`. Body's `reviewer` field
  ignored.
- `identity_verified=True` persistently for authenticated writes (still
  "session was signed by our secret", NOT "individual reviewer is
  uniquely identified" — see shared-credential warning).
- Frontend: `AuthGate` + `Login.tsx` + CSRF header auto-attach + 401 global
  event + sidebar Logout button + `/login` route outside the gate.
- 37 backend auth tests, 5 frontend auth tests. Zero new dependencies
  (uses stdlib + Starlette's bundled `BaseHTTPMiddleware`).

`automated-tested`. **Not manually-tested end-to-end** against a real
deploy. Manual verification is in progress (see §6).

---

## 5 · Deployment plan — V1 free-tier architecture

Approved deployment stack (`docs/PROJECT_STATUS.md` deployment notes):

- **Frontend**: Vercel Hobby (verify commercial-use clause for your
  hackathon prize structure; Cloudflare Pages Free is the drop-in
  replacement if Vercel's non-commercial clause is a problem).
- **Backend**: Render Free Web Service, uvicorn, env-driven
  `ALLOWED_ORIGINS`, APP_ENV=production. 15-min cold-start, no persistent
  disk.
- **Database**: Neon Free (0.5 GiB storage, 14-day inactive archival,
  ~191.9 CU-hours/month). Use pooled connection string.
- **PDFs**: committed synthetic PDFs under
  `datasets/synthetic/electrical-v1/source/pdf/`; startup reseed from the
  repo so judge-uploaded files that vanish on container restart don't
  break the demo baseline. No object storage dependency.
- **Auth**: five-account Phase 1 shipped; one `PROCUREAI_SESSION_SECRET`
  per environment, freshly generated, never shared.
- **No heartbeat pings**: both Render and Neon free-tier compute hours
  would be exhausted; accept cold starts in the demo narrative.
- **MCP**: stdio local only; not deployed. A screencast is the
  demonstration.

Deployment blockers remaining before publishing the Render URL:
1. Operator sets five real `PROCUREAI_USER_i_*` pairs + a fresh
   `PROCUREAI_SESSION_SECRET` (never reused from dev) in Render env.
2. Operator sets `ALLOWED_ORIGINS` to the actual Vercel origin + its
   preview-deploy regex.
3. Operator sets `APP_ENV=production` so docs are hidden and cookies are
   `Secure + SameSite=None`.
4. Operator sets `DATABASE_URL` to the Neon pooled string.
5. Operator commits `backend/.env.example` with blank slots (small
   follow-up — one file, no secrets).
6. Manual browser verification of the five-account login against the real
   deployed origin (cross-site cookie + CORS smoke test).

Deadlines (from `docs/ROADMAP.md`):
- **30 November 2026** — implementation + pre-deployment testing +
  security checks + initial deployment.
- **1–5 December 2026** — post-deployment stabilization.
- **6 December 2026** — final submission.

---

## 6 · Current task cursor (2026-11-24)

**G-4 reviewer identity E2E verification** is in progress. The plan is the
smallest manual-test path that doesn't touch the demo `xyz` project:

1. ✅ **Step 1 PASSED**: `/auth/me` returned `judge1` after login. User
   confirmed they are logged in as `judge1`.
2. ⏭ **Step 2 (next)**: identify one synthetic quotation PDF the UI can
   accept — recommend
   `datasets/synthetic/electrical-v1/source/pdf/quotation_meridian.pdf`
   (already in the repo; parse-items will resolve to the existing Meridian
   supplier automatically). Will create a **disposable scratch project**
   called `reviewer-identity-probe` through the UI and upload that one
   PDF.
3. ⏭ Step 3: Extract + Parse items on that single document inside the
   scratch project.
4. ⏭ Step 4: Review Queue → scratch project + Meridian → type `Attacker
   Fake` into the Reviewer input → decision `needs_more_info` → submit.
5. ⏭ Step 5: Verify the persisted reviewer is `judge1` (session username),
   `identity_verified: true`; the typed `Attacker Fake` was dropped
   server-side.
6. Optional: second pass as `judge2` to verify supersession preserves
   history with the new reviewer identity.

**Rule**: no approvals (only `needs_more_info`); disposable scratch
project only; the `xyz` project is read-only for this test.

---

## 7 · Known gaps (not yet closed)

### Deployment blockers (do not publish URL without these)
- Phase-1 auth cross-origin cookie + CORS behaviour not verified against
  the real Vercel → Render pair (automated tests use `http://testserver`
  same-origin).
- Fresh `PROCUREAI_SESSION_SECRET` for production — must be generated and
  never shared; prior-session cookies shown in a screenshot must not be
  signed by the prod secret.
- `backend/.env.example` still absent.
- `python-multipart` version in `.venv` — pin `>=0.0.18,<1.0` in
  `requirements.txt` recommended; CVE-2024-53981 (DoS) affects earlier
  versions.

### High-value demo polish
- Live `xyz` compliance_check rows still show old `non_compliant` on the
  three terminology-ladder rows (Northstar BOQ-004 trip_type, Northstar
  BOQ-009 finish, Meridian BOQ-009 finish). A single click of **Run
  SpecCheck** against xyz fixes this. The Meridian BOQ-009 case will show
  `unknown`, not `compliant`, because the structured attribute JSON seeds
  `"GI"` not `"hot_dip_GI"` — a **dataset-authoring inconsistency** flagged
  for a separate dataset fix.
- BidLevel on live xyz will show every cell as `QUOTED · missing freight`
  because freight is 0/43 populated. Correct behaviour; may want to
  explain in the submission narrative.
- Task 9 Slices 1–4 are `automated-tested` only — a manual browser
  sweep would promote them to `manually-tested`.
- MCP server never attached to a real MCP Inspector / Amber client —
  only in-process `server.call_tool()` has been exercised.
- Advisory-lock concurrency on `POST /review` remains code-inspection
  only.

### Known limitations (live with them)
- Stateless session: a stolen session cookie remains valid until TTL
  (default 8 h). Revocation = rotate `PROCUREAI_SESSION_SECRET`.
- Shared-credential auth: five accounts but no MFA, no per-user password
  rotation UI, no audit trail distinguishing in-session actions beyond
  `reviewer` column.
- No rate limiting (Render Free has no reverse proxy; operational
  mitigation is keeping the URL unlisted).
- No HTTPS redirect in-app — TLS terminates at the hosting ingress.
- Document-upload file-type validation is extension-only (no magic-byte
  check).
- Parser x-ranges tuned to the synthetic dataset layout — unseen PDFs will
  often fail-closed with "parse_failed".

### Deferred post-hackathon
- Alternative Finder, Vendor Discovery, Vendor Trust specialists.
- Lead-time prediction with calibrated ranges.
- Offline deployment (Ollama + Qwen 2.5 3B on GTX 1650, Docker Compose).
- Benchmark harness per specialist.
- `audit_event` table + inserts from mutating routes.
- OCR / multimodal document understanding.
- Supabase migration, GitHub Actions CI, notifications, i18n.

---

## 8 · Critical rules — never break these (CLAUDE.md compressed)

1. **Never modify project `xyz` data without explicit per-action
   permission.** Not its documents, not its matches, not its reviews, not
   its compliance_check rows. If a demo needs a mutation, use a
   disposable scratch project.
2. **Never run Git operations** (commit, push, rebase, reset, filter-
   branch, force-push). User handles all VCS through VS Code.
3. **Never start or stop dev servers** (`uvicorn`, `npm run dev`, etc.).
   User runs them.
4. **Never install dependencies without approval.** Propose first with a
   reason. `mcp` SDK was approved explicitly in Slice 5.
5. **Never run migrations or destructive DB operations without approval.**
   `DROP`, `TRUNCATE`, bulk `DELETE`, `alembic downgrade`, schema drops.
6. **Never expose, echo, or log secrets.** `.env` and passwords are
   user-managed; the audit-generated session secret stays off-screen.
7. **One task at a time.** Finish the manual-verification item in flight
   before starting another.
8. **Test before claiming completion.** A feature is `implemented` only
   after the real code path executes; `automated-tested` only after tests
   actually run and pass in this session; `manually-tested` only after
   the user confirmed with a specific action. Don't conflate.
9. **Report honest status.** When a test wasn't run, say so. When manual
   verification hasn't happened, say so. Use the four-tier vocabulary.
10. **Reuse before you add.** Existing primitives, services, helpers, and
    patterns come first. New abstractions, wrappers, options, or configs
    require a clear reason.
11. **Keep procurement data honest.** Never invent suppliers, prices,
    evidence, line items, or decisions. `unknown` ≠ `compliant`. Human
    review stays mandatory.
12. **No `Co-Authored-By: Claude`** or `Generated with Claude Code`
    trailers on commits (`includeCoAuthoredBy: false` is set).

---

## 9 · What this handoff does NOT cover (could not verify here)

- **Current live DB row counts** (I did not re-query PostgreSQL in this
  final write — numbers quoted from the last live check: 43 quote items,
  37 confirmed matches, 15 BOQ lines with seeded attributes, three
  suppliers Meridian/Northstar/Volteq).
- **Current `.env` contents** — user-managed; must be set correctly
  before auth works.
- **Current `.venv` dependency versions** — `python-multipart` pin bound
  is `>=0.0.9,<1.0`; the installed version is unknown without opening
  the venv. CVE-2024-53981 requires `>= 0.0.18`.
- **Vercel Hobby commercial-use clause** against Kaya's prize structure —
  user must verify this themselves before publishing.
- **Browser behaviour under the new cross-origin cookie config** —
  automated tests use same-origin `http://testserver`.
- **The exact username/password values** for the five configured
  accounts — I don't have them and will never ask.
- **Live SpecCheck rerun** against xyz with the new terminology ladders —
  user action pending.

---

## 10 · Pointers to the authoritative docs

- `CLAUDE.md` — project-wide working rules.
- `docs/PROJECT_STATUS.md` — full dated history (585+ lines).
- `docs/KAYA_CHALLENGE.md` — Kaya requirements + arch decisions.
- `docs/KAYA_GAP_ASSESSMENT.md` — Keep/Improve/Extend/Build classification.
- `docs/ROADMAP.md` — day-by-day plan + deadlines.
- `docs/DEVELOPMENT_LOG.md` — per-task shipping notes.
- `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/API.md`, `docs/TESTING.md`.

---

## 11 · First-turn checklist for the next session

Before writing any new code:

1. Read this file, then the current cursor in `docs/PROJECT_STATUS.md`
   (header + last entry).
2. If the user picks up the manual-verification trail: continue the
   G-4 reviewer-identity probe from Step 2 (create scratch project
   `reviewer-identity-probe`, upload
   `datasets/synthetic/electrical-v1/source/pdf/quotation_meridian.pdf`).
3. If the user pivots to a code task: honour the critical rules in §8,
   especially never touching `xyz` without explicit permission and never
   running Git / server / install commands unprompted.
4. Backend test baseline: **250 passing**; frontend: **72 passing**. Any
   new feature must not regress these counts.
5. Current date is **2026-11-24**. Deployment deadline **30 November
   2026**. Final submission **6 December 2026**.
