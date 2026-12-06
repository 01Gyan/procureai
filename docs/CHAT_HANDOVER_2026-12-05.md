# ProcureAI 2.0 — Chat handover (2026-12-05 / 06)

> Snapshot for a NEW chat (ChatGPT or a fresh Claude Code session) to pick up without re-asking.
> **Everything here is verified against the repo state at the time of writing** except where marked `NOT VERIFIED`.
> No credentials, tokens or `.env` values are reproduced.

---

## 0. Primary sources of truth (read these first)

1. **`CLAUDE.md`** — hard rules the user has fixed (git, runtime, DB, honesty). Session-start reads only this + next item.
2. **`docs/PROJECT_STATUS.md`** (first ~40 lines) — append-only status log; top = current state.
3. **`docs/HANDOFF_t31_registration.md`** — Phase 3.6h (registration + approval + invitations), the most recent work.
4. **`docs/HANDOFF_t31_final.md`** — T31 Phase 3.6f-09 + 3.6g sign-off from 2026-12-05.
5. **`PROJECT_HANDOVER_DOCUMENTATION/MASTER_HANDOVER.md`** — pre-existing cross-doc index (dated 2026-12-01; see §10 for staleness).

Code is still the final authority. `docs/API.md` and `docs/ARCHITECTURE.md` in the legacy location are marked stale by their newer counterparts in `PROJECT_HANDOVER_DOCUMENTATION/`.

---

## 1. Project overview

Evidence-driven procurement decision-support platform. Turns BOQs, RFQs, supplier quotations and datasheets into comparable, evidence-backed decisions that humans review. First demo vertical: electrical procurement. North star is the Kaya AI Grand Challenge Track-03 contract — see `docs/KAYA_CHALLENGE.md`.

Core modules: BidLevel · SpecCheck · Price Anomaly · RiskGraph · DecisionTrace · human review (all shipped).

### Technology stack (verified from code and manifests)

| Layer | Tech |
|---|---|
| Backend | Python 3, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, Argon2id (password hashing), psycopg (v3) |
| Database | PostgreSQL 18 |
| MCP | Read-only MCP server (`backend/app/mcp/server.py`), dual transport |
| Frontend | React + Vite + TanStack Query + react-router 7 + Tailwind + shadcn/ui-style components |
| Tests | pytest (backend), vitest + jsdom + @testing-library (frontend) |
| Deployment | Vercel (frontend), Render (backend), Neon (production DB) |
| Dev auth | HMAC-signed cookie session (V1 env-slot) + V2 DB-backed cookie (T31 MVP-3) |

---

## 2. Services, ports, URLs

| Where | Purpose | URL / host | Status at snapshot time |
|---|---|---|---|
| Dev frontend | Vite dev server | `http://127.0.0.1:5173` | NOT VERIFIED (not responding during this snapshot) |
| Dev backend | uvicorn (migration-test DB) | `http://127.0.0.1:8001` | NOT VERIFIED (not responding during this snapshot) |
| Earlier dev backend | uvicorn (production-mode, observed earlier this session) | `http://127.0.0.1:8000` | Was `app_env=production`; API routes 404 on that instance — DO NOT USE |
| Migration-test DB | Docker Postgres 18, trust auth, user `dryrun` | `127.0.0.1:5544/procureai_t31_migration_test` | DB only, service health NOT VERIFIED |
| Local dev DB | Native Postgres, protected | `localhost:5432/procureai` | PROTECTED — do not touch |
| Docker legacy | Older Docker stack on 5433 | `localhost:5433` | PROTECTED — do not touch |
| Neon | Production DB | (secret) | PROTECTED — never touch |
| Frontend prod | Vercel | per `vercel.json` | NOT VERIFIED here |
| Backend prod | Render | NOT VERIFIED this session | — |

### Environment variables used (never reproduced here)
- `DATABASE_URL` — must be scoped per invocation, not inherited.
- `APP_ENV` — `dev` or `production`; production hides Swagger/OpenAPI.
- `PROCUREAI_SESSION_SECRET` — HMAC secret for cookie sessions.
- `PROCUREAI_USER_{1..5}_USERNAME|PASSWORD` — the five V1 env-slot accounts.
- `ALLOWED_ORIGINS` — CORS allow-list.
- `VITE_API_BASE_URL` — frontend-side backend origin (defaults to `http://127.0.0.1:8000`).

---

## 3. Database safety rules (strict)

- **Only** `127.0.0.1:5544/procureai_t31_migration_test` is allowed for dev work.
- **Never** touch native `procureai` on `:5432`, the legacy Docker stack on `:5433`, or Neon production.
- Every tool invocation must **explicitly** override `DATABASE_URL` — never rely on inheritance.
- No migration, backfill, seed, destructive op, `pg_dump --clean`, or `alembic downgrade` without an explicit per-action `yes`.
- `backend/.env` is never read, echoed or logged.
- Reversible schema changes go via a new Alembic migration, never direct SQL.

---

## 4. Completed work — T18, T19, T30, T31 (verified from `docs/PROJECT_STATUS.md` + source)

### T18 / T19
Pre-existing in branch `main` (see commit `de1d86c "Complete T18 T19 deployment and T31 tenancy updates"`). T19 report: `T19_OFFLINE_TEST_REPORT.md`. Offline deployment audit: `OFFLINE_DEPLOYMENT_AUDIT.md`.

### T30 (MCP)
MCP server (`backend/app/mcp/server.py`) + dual transport. See `docs/HANDOFF_mcp_dual_transport.md`.

### T31 MVP-3 — tenancy + Platform Admin + audit (COMPLETE as of 2026-12-05; extended by 3.6h on 2026-12-06)

| Phase | Scope | Status |
|---|---|---|
| 3.6a | Platform Admin router skeleton + `GET /admin/stats` | shipped |
| 3.6b | Platform Admin dashboard counts + org list + create/rename/suspend/activate | shipped |
| 3.6c | AdminGate + AdminLogin + workspace separation | shipped |
| 3.6d | Platform Admin user management (list, create, update, suspend/activate, memberships, password reset) | shipped — `docs/HANDOFF_PHASE_3_6D_USER_MANAGEMENT.md` |
| 3.6e-01..06 | V2 DB-backed sessions, `require_v2_tenant_scope`, V1→V2 read/write route migrations, tenant stamping | shipped — `docs/HANDOFF_3_6e_06D.md`, `docs/HANDOFF_3_6e_06E.md` |
| 3.6e-07 | Legacy ownership backfill tooling + NOT NULL migration | shipped — `docs/HANDOFF_3_6e_07_step1..3.md` |
| 3.6f-01..06 | `audit_event` table + model + emitter + reader + request-ID middleware + V2 write wiring | shipped |
| 3.6f-07 | Admin audit wiring (6 org/membership mutations) | shipped |
| 3.6f-08 | Final audit architecture review (read-only, recommended Option A) | shipped |
| 3.6f-09 | Platform-attributed global user audit (5 user admin mutations) | shipped — `docs/HANDOFF_t31_final.md` |
| 3.6g | Audit History UI (`/audit`, `/admin/audit`) | shipped — `docs/HANDOFF_t31_final.md` |
| **3.6h** | **Public self-registration + approval + invitations + Organization-ID-free login** | **IMPLEMENTED / PENDING UI VERIFICATION** — `docs/HANDOFF_t31_registration.md` |

### Verification evidence this session (actually run)
- Backend `pytest tests/` on migration-test DB → **963 pass / 80 fail / 32 errors / 2 skipped** in 125.6 s. The +20 vs the prior 943 is the Phase 3.6h new tests. Every fail/error is pre-existing migration-0010 null-org fixture debt in ~15 unrelated test modules; no 3.6h regression.
- Focused T31-core + registration + login: **257 pass / 2 skipped** in 17.95 s.
- New `backend/tests/test_registration.py` → **20/20 pass**.
- Frontend `npx tsc --noEmit` → exit 0; `npx vitest run` → **194/194 pass** (25 files).
- DB counts on `procureai_t31_migration_test` before/after this session's non-destructive work: 12-table snapshot unchanged (see `docs/HANDOFF_t31_final.md` §5).

---

## 5. T31 Phase 3.6h implementation — exact landing points

### Backend
- Migration: `backend/alembic/versions/20261206_0012_registration_and_invitation.py` (**head: `20261206_0012`**). Creates `organization_registration` + `organization_invitation` + 5 indexes. Non-destructive.
- Models: `backend/app/models/organization_registration.py`, `backend/app/models/organization_invitation.py`.
- Router: `backend/app/api/registration.py` (public_router + admin_router).
- CSRF exemption: `backend/app/auth.py` whitelists `/register` and `/register/invitations/*`.
- Wiring: `backend/app/main.py` adds both routers.
- Auth: `backend/app/api/auth.py` — `/auth/login/org`'s `organization_id` is now optional. 0 memberships → 401; 1 → signed in; 2+ → picker response.
- `TenantContext.user_id` / `role` relaxed to `Optional[UUID] / Optional[str]` so unauth `registration.submitted` can still emit an audit row.

### Frontend
- Login rewrite (`frontend/src/pages/Login.tsx`) — org-id input removed; picker branch; register link.
- New pages: `pages/Register.tsx`, `pages/RegisterSubmitted.tsx`, `pages/InviteAccept.tsx`, `pages/admin/Registrations.tsx`, `pages/admin/Invitations.tsx`.
- Routes added: `/register`, `/register/submitted`, `/invitations/:token`, `/admin/registrations`, `/admin/invitations`.
- Admin dashboard buttons added in `pages/admin/AdminHome.tsx`.
- `lib/api.ts` typed helpers (`submitRegistration`, `getInvitationPreview`, `acceptInvitation`, `listRegistrations`, `approveRegistration`, `rejectRegistration`, `createInvitation`, updated `loginOrg` return type).

### Audit actions emitted
`registration.submitted|approved|rejected`, `invitation.created|accepted`, plus `organization.created` + `membership.added` from approve. All metadata uses only allow-listed keys — never passwords, hashes, tokens, session cookies, free-text beyond `reason`.

---

## 6. T31 UI walkthrough — current state (truth, not wishful)

A walkthrough was attempted end-to-end this session against `http://127.0.0.1:5173` + `http://127.0.0.1:8001`. Results actually observed:

| Step | Scenario | Result |
|---|---|---|
| 1 | Buyer `/register` with unique test details (`TEST-3.6h-buyer-1206a`, `test-buyer-1206a@example.com`) | **PASS** — redirected to `/register/submitted`; 1st attempt returned 404 because the running uvicorn predated the 3.6h routes; after the user restarted the backend, 2nd attempt returned 202 + the row was created. |
| 2 | Pending buyer login at `/login` | **PASS** — 401 "Invalid credentials or no active workspace." |
| 3 | Platform Admin sign in at `/admin/login` | **BLOCKED** — awaiting user to enter credentials directly in the browser (session ended before they did). |
| 4 | Approve the Buyer at `/admin/registrations` | **BLOCKED** — depends on step 3. |
| 5 | Buyer login after approval | **BLOCKED** — depends on step 4. |
| 6 | Supplier register + approve + login | **BLOCKED** — depends on step 3. |
| 7 | Create an invitation at `/admin/invitations` | **BLOCKED** — depends on step 3. |
| 8 | Invitation preview + accept + single-use | **BLOCKED** — depends on step 7. |
| 9 | Audit evidence at `/admin/audit` | **BLOCKED** — depends on step 3. |
| 10 | Pending/rejected/unauth cannot reach protected routes | **PARTIAL PASS** (step 2 covered pending login; rejected + unauth-protected-route coverage still BLOCKED on step 3). |

### Test data to preserve for cleanup (do NOT delete in a handover session)
Row that was really inserted this session on the migration-test DB:
- `organization_registration` row with `applicant_email='test-buyer-1206a@example.com'`, `organization_name='TEST-3.6h-buyer-1206a'`, `kind='buyer'`, `status='pending'`. Smoke-test password: redacted.

No other row was approved or rejected during this session.

---

## 7. Backend / frontend connectivity issue and last known state

At the time of writing this handover:
- `curl http://127.0.0.1:5173/` → **no response** (timeout). Vite not running.
- `curl http://127.0.0.1:8001/health` → **no response** (timeout). uvicorn not running.
- Earlier this session, `http://127.0.0.1:8000/health` was reachable and returned `{"status":"ok","app_env":"production"}`. That production-mode instance exposes NO API routes (every path 404). Do not point the frontend at it.

Known "gotcha" that will bite the next session:
- Before 2026-12-06 the frontend's default `VITE_API_BASE_URL` was `http://127.0.0.1:8000` (see `frontend/src/lib/api.ts`). The dev backend during the walkthrough was on `:8001`. The user must either set `VITE_API_BASE_URL=http://127.0.0.1:8001` in `frontend/.env` (or `.env.local`) before `npm run dev`, or run uvicorn on `:8000` in dev mode.
- A uvicorn started before 3.6h code was added will return 404 on `/register`. Any restart must reload after `git pull` / `git status` shows 3.6h files present.

---

## 8. Remaining T31 tasks + exact next action

1. **User signs in as Platform Admin** in the browser pane at `/admin/login` (new session's responsibility to set this up and ask the user).
2. Resume walkthrough steps 3 → 10 from `docs/HANDOFF_t31_registration.md` §11. Reuse the same test identifiers listed in §6 above.
3. After step 10, decide on sign-off. If every step PASSes, mark Phase 3.6h **COMPLETED & VERIFIED** in `docs/PROJECT_STATUS.md` + a short entry in `docs/HANDOFF_t31_registration.md`.
4. T31 is then fully signed off. Proceed to T21 (see §11).

Nothing else is blocking T31.

---

## 9. Known bugs, limitations, technical debt, risks

| Area | Issue | Owner / resolution |
|---|---|---|
| Backend tests | ~80 pre-existing failures + 32 errors in ~15 unrelated test modules (`test_bidlevel.py`, `test_mcp_contract.py`, `test_attribute_seed.py`, `test_anomaly_peer_stats.py`, `test_backfill_organization_ids.py`, `test_export_backfill_templates.py`, `test_seed_platform_admin.py`, etc.). Root cause: ORM-seeded Project/Document rows lack `organization_id` since migration 0010 made it NOT NULL. | Dedicated fixture-cleanup turn. No production impact. Documented in previous status entries. |
| Rate limits | `FixedWindowRateLimiter` is per-process. Multi-worker deploys get worker × limit. | Swap for Redis before horizontal scaling. |
| Sessions | No server-side revocation store. Password reset does not invalidate existing cookies. For PSAs, suspend+activate forces re-auth; for others, suspend blocks next login. | Known limitation since 3.6d. |
| Audit | Metadata substring blocklist is fail-closed. Legitimate names containing `password`, `token`, `csrf`, `hash`, `bearer`, etc. will break the emit and roll the transaction back → 400. | Intentional. Admin rephrases or expands allow-list after review. |
| Request-ID | Not cryptographically bound to a session. Correlation aid only. | Known; document. |
| Invitations | No email delivery; admin shares `/invitations/<token>` URL out-of-band. No GC job for expired invitations. | Deferred. |
| Walkthrough | UI steps 3-10 not performed this session. | Resume next session (see §8). |
| Frontend defaults | `VITE_API_BASE_URL` default `:8000` collides with a production-mode uvicorn on the same port. | New session must set it to `:8001` or move the dev backend. |
| Documentation | `docs/API.md` and `docs/ARCHITECTURE.md` (legacy) are stale — do not read them standalone. | Flagged by `PROJECT_HANDOVER_DOCUMENTATION/API_DOCUMENTATION.md` + `ARCHITECTURE.md`. |

---

## 10. Markdown file inventory

Only project-maintained files. `node_modules/`, `.venv/`, `.pytest_cache/`, `dist/` excluded.

### 10.1 Root

| File | Purpose | Status | Read for new session? |
|---|---|---|---|
| [README.md](../README.md) | Public-facing project README | Current | Yes |
| [CHANGELOG.md](../CHANGELOG.md) | Change log | Current, hand-curated | Scan |
| [CLAUDE.md](../CLAUDE.md) | **Mandatory rules for Claude** | Current | **MUST** |
| [DESIGN.md](../DESIGN.md) | Design system reference (impeccable) | Current | Scan when touching UI |
| [PRODUCT.md](../PRODUCT.md) | Product brief | Current | Yes for product context |
| [OFFLINE_DEPLOYMENT_AUDIT.md](../OFFLINE_DEPLOYMENT_AUDIT.md) | Offline-deployment audit | Historical, T19 | Only for offline work |
| [T19_OFFLINE_TEST_REPORT.md](../T19_OFFLINE_TEST_REPORT.md) | T19 isolation + e2e verification report | Historical | Only if revisiting T19 |

### 10.2 `docs/` (living project docs)

| File | Purpose | Status | Read? |
|---|---|---|---|
| [docs/PROJECT_STATUS.md](PROJECT_STATUS.md) | Append-only status log, newest first | **Primary source of truth** | **Yes — top ~40 lines** |
| [docs/KAYA_CHALLENGE.md](KAYA_CHALLENGE.md) | Kaya Track-03 contract (north star) | Current | Yes |
| [docs/KAYA_GAP_ASSESSMENT.md](KAYA_GAP_ASSESSMENT.md) | Kaya gap/prioritisation (2026-11-22) | Reference for sequencing | Yes for roadmap context |
| [docs/ROADMAP.md](ROADMAP.md) | High-level roadmap (phases 1-3) | Reference | Scan |
| [docs/DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) | Hand-written dev log | Historical | No unless digging history |
| [docs/SESSION_HANDOFF.md](SESSION_HANDOFF.md) | Older session handoff (2026-11-24) | Historical | No |
| [docs/API.md](API.md) | Legacy API doc | **Stale** — ignore | No |
| [docs/ARCHITECTURE.md](ARCHITECTURE.md) | Legacy architecture doc | **Stale** — ignore | No |
| [docs/DATABASE.md](DATABASE.md) | DB notes | Mostly current; cross-check with code | Scan |
| [docs/TESTING.md](TESTING.md) | Testing strategy | Current | Yes when writing tests |
| [docs/HANDOFF_t31_registration.md](HANDOFF_t31_registration.md) | **Phase 3.6h handover (most recent)** | Current | **Yes** |
| [docs/HANDOFF_t31_final.md](HANDOFF_t31_final.md) | T31 3.6f-09 + 3.6g sign-off (2026-12-05) | Current | Yes |
| [docs/HANDOFF_PHASE_3_6D_USER_MANAGEMENT.md](HANDOFF_PHASE_3_6D_USER_MANAGEMENT.md) | 3.6d user mgmt | Current | Yes |
| [docs/HANDOFF_3_6e_06D.md](HANDOFF_3_6e_06D.md) | 3.6e-06D read-endpoint migration | Current | Reference |
| [docs/HANDOFF_3_6e_06E.md](HANDOFF_3_6e_06E.md) | 3.6e-06E mutation migration | Current | Reference |
| [docs/HANDOFF_3_6e_07_step1.md](HANDOFF_3_6e_07_step1.md) | 3.6e-07 backfill tooling | Current | Reference |
| [docs/HANDOFF_3_6e_07_step2.md](HANDOFF_3_6e_07_step2.md) | 3.6e-07 NOT NULL migration | Current | Reference |
| [docs/HANDOFF_3_6e_07_step3.md](HANDOFF_3_6e_07_step3.md) | 3.6e-07 mapping exports | Current | Reference |
| [docs/HANDOFF_mcp_dual_transport.md](HANDOFF_mcp_dual_transport.md) | T30 MCP dual transport | Historical | Scan for MCP work |
| [docs/HANDOFF_bidlevel_cell_pick_fix.md](HANDOFF_bidlevel_cell_pick_fix.md) | BidLevel supplier-cell selection | Historical | No |
| [docs/HANDOFF_link_supplier.md](HANDOFF_link_supplier.md) | Explicit supplier↔quotation linking | Historical | No |
| [docs/HANDOFF_matching_prune.md](HANDOFF_matching_prune.md) | Stale-match pruning | Historical | No |
| [docs/HANDOFF_quote_parsing.md](HANDOFF_quote_parsing.md) | Quote parsing (XLS/CSV/DOCX) | Historical | No |
| [docs/HANDOFF_seed_scope.md](HANDOFF_seed_scope.md) | Scoped datasheet seeding | Historical | No |
| [docs/HANDOFF_supplier_link_ui.md](HANDOFF_supplier_link_ui.md) | Supplier linking UI | Historical | No |
| [docs/CHAT_HANDOVER_2026-12-05.md](CHAT_HANDOVER_2026-12-05.md) | **This file** | Current | **Yes** |

### 10.3 `PROJECT_HANDOVER_DOCUMENTATION/` (cross-doc index set, dated 2026-12-01)

| File | Purpose | Status |
|---|---|---|
| [MASTER_HANDOVER.md](../PROJECT_HANDOVER_DOCUMENTATION/MASTER_HANDOVER.md) | Index of this folder | 2026-12-01, pre-3.6f/g/h — partially stale |
| [README.md](../PROJECT_HANDOVER_DOCUMENTATION/README.md) | Package intro | 2026-12-01 |
| [PROJECT_OVERVIEW.md](../PROJECT_HANDOVER_DOCUMENTATION/PROJECT_OVERVIEW.md) | What ProcureAI is | Current |
| [ARCHITECTURE.md](../PROJECT_HANDOVER_DOCUMENTATION/ARCHITECTURE.md) | Architecture snapshot | 2026-12-01; mostly current (T31 wiring reflected) |
| [API_DOCUMENTATION.md](../PROJECT_HANDOVER_DOCUMENTATION/API_DOCUMENTATION.md) | Grouped-by-router API surface | 2026-12-01; **missing 3.6h routes** |
| [FRONTEND_DOCUMENTATION.md](../PROJECT_HANDOVER_DOCUMENTATION/FRONTEND_DOCUMENTATION.md) | Frontend stack + routes | 2026-12-01; **missing 3.6h pages** |
| [DATABASE_DOCUMENTATION.md](../PROJECT_HANDOVER_DOCUMENTATION/DATABASE_DOCUMENTATION.md) | Schema snapshot | 2026-12-01; **missing `organization_registration` + `organization_invitation`** |
| [BUSINESS_LOGIC_AND_VALIDATIONS.md](../PROJECT_HANDOVER_DOCUMENTATION/BUSINESS_LOGIC_AND_VALIDATIONS.md) | Enforced business rules | Current |
| [DEVELOPMENT_DECISIONS.md](../PROJECT_HANDOVER_DOCUMENTATION/DEVELOPMENT_DECISIONS.md) | Fixed decisions | Current |
| [DEVELOPMENT_RULES.md](../PROJECT_HANDOVER_DOCUMENTATION/DEVELOPMENT_RULES.md) | Hard rules | Current |
| [BUGS_AND_KNOWN_ISSUES.md](../PROJECT_HANDOVER_DOCUMENTATION/BUGS_AND_KNOWN_ISSUES.md) | Bugs + limitations | Current; cross-check §9 above |
| [COMPLETED_TASKS.md](../PROJECT_HANDOVER_DOCUMENTATION/COMPLETED_TASKS.md) | Completed task log | 2026-12-01 — add 3.6f-09, 3.6g, 3.6h on next pass |
| [PENDING_TASKS.md](../PROJECT_HANDOVER_DOCUMENTATION/PENDING_TASKS.md) | Pending task list | 2026-12-01 |
| [FUTURE_ROADMAP.md](../PROJECT_HANDOVER_DOCUMENTATION/FUTURE_ROADMAP.md) | T20–T29 roadmap framing | Current |
| [NEXT_STEPS.md](../PROJECT_HANDOVER_DOCUMENTATION/NEXT_STEPS.md) | Where the 12-01 session stopped | Historical |
| [TASK_TRACKER.md](../PROJECT_HANDOVER_DOCUMENTATION/TASK_TRACKER.md) | Priority/status table | 2026-12-01 |
| [TIMELINE.md](../PROJECT_HANDOVER_DOCUMENTATION/TIMELINE.md) | Chronological reconstruction | Historical |
| [IMPLEMENTATION_HISTORY.md](../PROJECT_HANDOVER_DOCUMENTATION/IMPLEMENTATION_HISTORY.md) | Points at `docs/PROJECT_STATUS.md` | Current pointer |

> **Important:** `PROJECT_HANDOVER_DOCUMENTATION/` was generated on 2026-12-01 and has NOT been refreshed for 3.6f-07…09, 3.6g, or 3.6h. Trust `docs/PROJECT_STATUS.md` + the 3.6h/3.6f-final handoffs where they disagree.

### 10.4 Sub-package READMEs

| File | Purpose | Status |
|---|---|---|
| [backend/README.md](../backend/README.md) | Backend dev setup | Current |
| [frontend/README.md](../frontend/README.md) | Frontend dev setup | Current |
| [backend/alembic/README.md](../backend/alembic/README.md) | Migration conventions | Current |
| [benchmarks/README.md](../benchmarks/README.md) | Specialist evaluation harness (T21-related) | Current |
| [datasets/synthetic/electrical-v1/README.md](../datasets/synthetic/electrical-v1/README.md) | Synthetic electrical dataset | Current |
| [frontend/public/fonts/README.md](../frontend/public/fonts/README.md) | Vendored fonts | Current |

### 10.5 Task-local notes

| File | Purpose | Status |
|---|---|---|
| [t31_backfill_mapping_proposals/mapping_classification.md](../t31_backfill_mapping_proposals/mapping_classification.md) | 3.6e-07 ownership classification | Historical, reference |
| [t31_backfill_mapping_proposals/preservation_strategy.md](../t31_backfill_mapping_proposals/preservation_strategy.md) | 3.6e-07 preservation strategy | Historical, reference |

### 10.6 Potentially outdated or fully stale

- `docs/API.md` — stale per `PROJECT_HANDOVER_DOCUMENTATION/API_DOCUMENTATION.md`. Do not use.
- `docs/ARCHITECTURE.md` — stale per `PROJECT_HANDOVER_DOCUMENTATION/ARCHITECTURE.md`. Do not use.
- `PROJECT_HANDOVER_DOCUMENTATION/*.md` dated 2026-12-01 — predate 3.6f-07…09, 3.6g, 3.6h.
- `docs/SESSION_HANDOFF.md` — 2026-11-24 snapshot. Historical only.

### 10.7 Not found but expected to exist in some team setups

None identified this session.

---

## 11. Future roadmap — agreed order

(from the user's explicit instruction this session; also partly in `docs/KAYA_GAP_ASSESSMENT.md` and `PROJECT_HANDOVER_DOCUMENTATION/FUTURE_ROADMAP.md`)

1. **Finish T31 verification + sign-off** (§8).
2. **T21 — Labelled Benchmarks.** Dedicated benchmark DB required *before* implementation — see §12.
3. **T20 — Lead-time Prediction.**
4. **T23 — Schedule-Risk.**
5. **T22 — Alternative Finder / Vendor Trust.**
6. **T24 — Semantic SpecCheck.**
7. **T25 — Matching Re-ranker.**
8. **T26 — Evidence Viewer.**
9. **T27 — Audit Logs.** First action: **assess the existing T31 audit implementation** before adding anything — may already satisfy requirements.
10. **T28 — Memory / Background Workers.**
11. **T29 — OCR Fallback.**

**T30 is complete.** Do NOT start any of these inside the handover task — docs only.

---

## 12. T21 — dedicated benchmark database prerequisite

Before writing T21 code:
- Provision a **new, separate** Postgres database (not `procureai`, not `procureai_t31_migration_test`, not Neon).
- Decide host/port — the current 5432/5433/5544 ports are protected. T21 should use a new port (e.g. 5545 or 5546) with its own Docker service.
- Load the synthetic `datasets/synthetic/electrical-v1/` into it fresh — never mix benchmark data with any other DB.
- Add explicit safety gates in any T21 script following the existing pattern (`scripts.seed_platform_admin.apply_safety_gates` / backfill script style).
- Only then proceed to the specialist evaluation harness under `benchmarks/`.

`benchmarks/README.md` already outlines the harness.

---

## 13. Git state (verified from `git status --short` + `git log`)

- **Branch:** `main`
- **Last commit:** `de1d86c Complete T18 T19 deployment and T31 tenancy updates`
- **Working tree:** 92 changed/new paths (modified + untracked). All of them belong to T31 Phase 3.6a–3.6h plus new tests + new handover docs. **No uncommitted change outside T31 scope.**
- **Restrictions (`CLAUDE.md`):** the user runs every commit / push / rebase / reset / force-* themselves. Do NOT run `git add|commit|push|rebase|reset --hard|filter-branch` on your own. Propose a commit in the wrap-up and wait for explicit "yes". Never add Claude attribution trailers.
- **Recent commits (full session scope):** see §4 commit `de1d86c` above.

---

## 14. Startup + testing commands (no secrets)

> The user runs servers themselves in VS Code. Never start or stop a server without an explicit per-turn ask.

### Backend (dev + migration-test DB)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
$env:APP_ENV = "dev"
$env:DATABASE_URL = "postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_migration_test"
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

### Frontend

```powershell
cd frontend
# Match the dev backend port:
$env:VITE_API_BASE_URL = "http://127.0.0.1:8001"
npm run dev
```

### Apply migrations (migration-test DB only)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
$env:DATABASE_URL = "postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_migration_test"
alembic upgrade head
```

### Backend tests

```powershell
cd backend
$env:DATABASE_URL = "postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_migration_test"
.\.venv\Scripts\python.exe -m pytest tests/ -q
```

### Frontend tests + type check

```powershell
cd frontend
npx tsc --noEmit
npm test
```

---

## 15. Important design decisions + security rules

- **No auto-decisions.** Every supplier award is reviewed by a human. The system never auto-awards.
- **Missing evidence is `unknown`.** Never invent data, scores, flags or matches.
- **V2 cookie is the only sanctioned tenant-scoped session.** V1 legacy env-slot sessions are refused on business routes behind `require_v2_tenant_scope` and on admin routes behind `require_platform_super_admin`.
- **Tenant stamping is server-side.** `organization_id` is NEVER read from the request body/query/header; it comes from the validated `TenantContext.organization_id`.
- **Audit metadata allow-list** (`backend/app/services/audit.py`): `name, status, role, reason, before, after, count, filename, content_type, kind`. Substring blocklist: `password, token, cookie, secret, api_key, apikey, authorization, bearer, credential, csrf, private_key, hash, storage_ref`. 2 KiB cap. Fail-closed before `db.add`.
- **Argon2id** for user passwords; SHA-256 for invitation tokens (high-entropy CSPRNG, single-use).
- **Rate limiting** is per-process and best-effort. Not a security boundary on its own.
- **CSRF** is double-submit (cookie + `X-CSRF-Token` header) + HMAC validation against the session nonce. Exempted paths: `/auth/login`, `/auth/login/org`, `/register`, `/register/invitations/*`.
- **CORS** is env-driven (`ALLOWED_ORIGINS`), tight methods/headers, credentials allowed.
- **Honesty**: never claim a test passed if it was not run; never claim a service is running without checking.

---

## 16. Recommended reading order for the NEW chat

1. [`CLAUDE.md`](../CLAUDE.md) — rules the next session must follow.
2. [`docs/PROJECT_STATUS.md`](PROJECT_STATUS.md) — first ~40 lines ONLY.
3. [`docs/CHAT_HANDOVER_2026-12-05.md`](CHAT_HANDOVER_2026-12-05.md) — this file.
4. [`docs/HANDOFF_t31_registration.md`](HANDOFF_t31_registration.md) — the phase whose UI walkthrough must be finished.
5. [`docs/HANDOFF_t31_final.md`](HANDOFF_t31_final.md) — recent audit + UI sign-off.
6. [`docs/KAYA_CHALLENGE.md`](KAYA_CHALLENGE.md) — north star (skim).
7. [`PROJECT_HANDOVER_DOCUMENTATION/PROJECT_OVERVIEW.md`](../PROJECT_HANDOVER_DOCUMENTATION/PROJECT_OVERVIEW.md) + `BUSINESS_LOGIC_AND_VALIDATIONS.md` — product + rules context (treat the 12-01 date as snapshot).
8. Code when the task needs it. Reach for `docs/API.md` / `docs/ARCHITECTURE.md` **only** to cross-check against newer docs — they are stale.

---

## 17. Next steps for the new chat (concrete)

1. Read §0 + §16 above.
2. Verify the dev backend + frontend are up (`curl :5173`, `curl :8001/health` → expect `app_env=dev`). If not, ask the user to start them using §14's commands.
3. Open the Browser pane at `http://127.0.0.1:5173/admin/login` and ask the user to sign in as Platform Admin.
4. Resume Phase 3.6h walkthrough steps 3-10 from §8 + §6. Reuse the test identifiers already inserted this session.
5. If every step passes, update `docs/PROJECT_STATUS.md` with a final 3.6h COMPLETED & VERIFIED entry.
6. Propose, do not execute, the next-roadmap transition to T21 (§11, §12). Wait for the user's go-ahead.

---

## 18. What was NOT verified for this handover

- `http://127.0.0.1:5173` and `http://127.0.0.1:8001` were not reachable when writing this doc — marked `NOT VERIFIED` in §2 and §7 instead of assumed up.
- Production deploy state (Vercel + Render + Neon) — not probed. Marked `NOT VERIFIED`.
- UI walkthrough steps 3–10 — BLOCKED, listed as such in §6.
- Cross-package link URLs in this doc are relative paths; a few depend on how the reader opens them. The paths themselves were derived from the filesystem.

---

## 19. Confirmation (this task only)

This task changed:
- `docs/CHAT_HANDOVER_2026-12-05.md` (new) — THIS FILE.

This task did NOT change:
- Any application source file.
- Any database row or schema.
- Any Docker container or service.
- Any Alembic migration (head stays `20261206_0012`, same as the start of the task).
- Any Git state (no `git add` / `git commit` / `git push` / `git reset` / `git stash`).
- Any `.env` or secrets (none read or echoed).
- Any UI walkthrough test data that was inserted earlier this session.

End of handover.
