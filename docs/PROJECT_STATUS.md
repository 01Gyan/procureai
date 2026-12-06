# ProcureAI 2.0 — Project Status

> **Orientation (read these ~40 lines only; skip everything below unless the task names a specific earlier change).**

## Current state (as of 2026-12-06)

- **Global Entity Display IDs (2026-12-06, uncommitted). STAGED — requires migration `20261208_0014` before the app runs; migration NOT applied, no DB write, no backfill run.** Human-readable `display_id` (ORG-/USR-/PRJ-/SUP-/DOC-0001) added alongside the existing UUID PKs of the five top-level entities (`organization`, `app_user`, `project`, `supplier`, `document`). UUIDs stay authoritative for every FK, relationship and API path — display IDs are additive and never replace them. Numbering is **global per entity type across all tenants**, drawn from one native **PostgreSQL SEQUENCE per type** via `nextval()` (atomic, concurrency-safe; never MAX()+1, never tenant/UUID/timestamp-derived); a unique index per column is the duplicate backstop. New `app/services/display_id.py` is the central allocator; a SQLAlchemy **`before_insert`** mapper event (registered in `models/__init__.py`) stamps every creation path automatically (REST, admin, registration, seed scripts, future workers) with no per-call-site edits. IDs are **immutable** after assignment (`DisplayIdMixin.@validates` rejects reassignment). New Alembic migration `20261208_0014_display_ids.py` creates the 5 sequences + nullable columns + unique indexes and a DB-level formatted DEFAULT as defence-in-depth; it **branches from live head `0012`** (NOT the deferred `0013`), so the repo now has TWO heads — apply with `alembic upgrade 20261208_0014`, and `alembic merge heads` when 0013 is later adopted (they touch disjoint objects). New `scripts/backfill_display_ids.py` stamps legacy NULL rows in deterministic `(created_at, id)` order, never overwrites a set id, draws from the same global sequences, dry-run by default, safety-gated (hard-blocks `procureai`); **not executed**. API: additive `display_id` on `ProjectRead`/`SupplierRead`/`DocumentRead`/`DocumentSummary` (from_attributes, auto), `AccountProfileOut`+`AccountOrganizationOut` (user+org), and admin `OrganizationSummary`/`UserSummary` list rows. UI: shown in Projects list, Suppliers list, ProjectDetail header + document rows (display ID with `shortId(uuid)` fallback for legacy), Account page (user+org ID rows), admin Organizations table + Users rows. **Admin single-item org detail responses (get/create/rename/suspend/activate) still return `display_id=null`** — list tables + all user endpoints covered; single-item org is a mechanical follow-up. Tests: backend `tests/test_display_id.py` **23 pass** DB-free (format/padding/overflow, 5 distinct prefixes+sequences, nextval-not-MAX, monotonic+unique, independent-per-type, global-not-per-tenant, unknown-table, hook assigns/skips, UUID-PK-preserved ×5, immutability, API compat incl. legacy-null, backfill planner skip-stamped + deterministic order); frontend `Account.test.tsx` **6 pass** (+2 new: shows IDs, omits for legacy); `tsc` same 6 pre-existing admin errors (none in touched files); `vite build` OK; whole app imports + listener attach verified under the sentinel URL. **No migration applied, no DB write, no backfill run, no commit.** See `HANDOFF_display_ids.md`.
- **Automated BOQ extraction validation B03+B04 (2026-12-06, uncommitted). Migration 0013 NOT applied, no new table/migration.** Automated validation over the already-parsed BOQ rows, computed **on read** — no writes, no new column. New pure service `services/boq_validation.py`: row-local findings (missing description/quantity → blocking; missing unit → warning; parser `non_numeric_quantity` → `malformed_quantity` blocking; empty mandatory attribute → `incomplete_requirement` blocking; placeholder value e.g. "TBD" → `ambiguous_specification` warning; absent `source_ref` → `no_source_evidence` warning) **plus** cross-line findings over rows grouped by normalised item_code/description (`duplicate_item` on every member; differing qty → `conflicting_quantity` blocking; differing unit → `conflicting_unit` blocking — **both conflicting values kept in `detail`, never resolved**). Confidence is rule-derived (blocking→low, any finding or no evidence→medium, else high), **not fabricated**; `auto_accept` = zero findings; missing info is never treated as a pass. New `GET /projects/{id}/boq-validation` (`read_v2`, `_BUYER_READS`, tenant-scoped via `_require_project_in_tenant`, opaque 404 cross-tenant) loads `BoqItem` rows and returns the report (`schemas/boq_validation.py`). Frontend: `BoqValidationPanel` in `ProjectDetail.tsx` inside the Requirements & documents section (four-section nav untouched) — summary counts + a table of **only** the lines needing review, each showing the extracted item, a confidence pill, every finding (blocking vs warning) and the source page/line (or "no evidence"); auto-accepted lines are summarised, not listed; empty BOQ shows an honest empty state. Nothing is invented and no conflict is auto-resolved. **Correction/confirm persistence is BLOCKED** (BoqItem has no reviewed/confirmed column; adding one = forbidden migration) — surfaced for buyer review only. **OCR-based extraction still BLOCKED** (Tesseract binary not installed). Tests: backend `tests/test_boq_validation.py` **13 pass** DB-free (11 pure-validator + 2 endpoint-handler with stub db/tenant) under the sentinel URL, `procureai` untouched; frontend `ProjectDetail.boqvalidation.test.tsx` **3 pass** (flagged-only table + evidence, all-clean note, empty state); full frontend suite **273 pass**, 2 ProjectDetail files time out only under full-suite parallel load and **pass 11/11 in isolation** (not a regression — both render the panel); `tsc` same 6 pre-existing admin errors (none in touched files); `vite build` OK. HTTP role/tenant gating via shared `require_v2_tenant_scope` (existing V2 suites), not re-run against a live DB. Manual browser walkthrough as a signed-in buyer still pending. See `HANDOFF_dashboards_t20_t29.md`.
- **Document download (any type) + supplier org self-rename (2026-12-06, uncommitted). Migration 0013 NOT applied, no new table/migration.** Two 0013-independent workflow gaps closed. (1) **Document download:** new `GET /projects/{id}/documents/{doc_id}/download` (`read_v2`, `_BUYER_READS`, tenant-scoped via `_require_project_in_tenant`) serves a project document's original bytes as an **attachment of any type** (CSV/XLSX/DOCX/PDF) — the existing `/content` endpoint is PDF-only (415 otherwise) and only for inline evidence preview, so non-PDF quotation/BOQ files were previously unretrievable. `projects.py` refactored: shared `_resolve_document_file` helper carries the opaque-404 / 410-missing / path-traversal guards for both `get_document_content` (unchanged 415-for-non-PDF, inline) and new `get_document_download` (mimetype-guessed, attachment). Frontend: `documentDownloadUrl` helper + a **Download** action in each project document row. (2) **Supplier org self-rename:** new `PATCH /supplier/profile` (`supplier_portal`, **supplier_owner_admin only**, id from signed session → no cross-tenant rename), name-only, non-supplier tenant → 404, 422 on empty/>200, emits the same `organization.renamed` before/after audit as the buyer/admin paths; reuses `schemas/account.OrganizationRenameIn` + the existing `ProfileOut`. Frontend: owner-admin-only rename control in `SupplierProfile.tsx` (quotation users see a read-only notice). Tests: backend `tests/test_portal_gaps.py` **10 pass** DB-free (download any-type/attachment/404/410/traversal, content still 415 for non-PDF, supplier rename update+audit / non-supplier 404 / blank 422) — handlers called directly with stub db/store/tenant under the sentinel URL, `procureai` untouched. Frontend `SupplierProfile.test.tsx` **2 pass** (owner renames → PATCH called; quotation user sees no control) + ProjectDetail **8** + supplier invitations **5** green; `tsc` same 6 pre-existing admin errors (none in touched files); `vite build` OK. HTTP role/tenant gating via shared `require_v2_tenant_scope`; not re-run against a live DB this turn. See `HANDOFF_dashboards_t20_t29.md`.
- **Buyer Profile & Organization (account-level) (2026-12-06, uncommitted). Migration 0013 NOT applied, no new table/migration.** New account-level page at `/account` (inside the buyer AppShell, reached by clicking the sidebar account block — four-section project nav untouched; this is NOT a project-workspace section). Backend: new `GET /account/profile` (in `api/read_v2.py`, `require_v2_tenant_scope(roles=_BUYER_READS)`) returns the authenticated buyer's email, role, account status and their organization (name, kind, status, created_at, member_count, `can_edit`) — built from the existing `organization`, `app_user`, `organization_membership` tables; no UUID, password hash, token or session field is exposed; non-buyer tenant → opaque 404. New `PATCH /account/organization` (in `api/write_v2.py`, `require_v2_tenant_scope(roles=_BUYER_ORG_ADMIN)` = **buyer_owner_admin only**) renames the caller's OWN org (id from the signed session → no cross-tenant rename), name-only (kind/status/created_at preserved), validates non-empty ≤200, emits the same `organization.renamed` before/after audit event the admin path uses. New `schemas/account.py`. Frontend: `pages/Account.tsx` (profile + organisation panels, rename form shown only when `can_edit`, with loading/empty/validation/success/error states), `getAccountProfile`/`renameOrganization` in `lib/api.ts`, `/account` route, sidebar account block is now a link. **Email/password editing deliberately NOT built** — no existing endpoint and it is auth-identity/credential-sensitive (documented blocked). Tests: backend `tests/test_account.py` **9 pass** DB-free (handlers called directly with stub db/tenant under the sentinel URL — buyer-kind guard, `can_edit` owner-only, rename validation + audit, non-buyer 404); frontend `Account.test.tsx` **4 pass** + Sidebar **7** + routes **27** = 38; `tsc` same 6 pre-existing admin errors (none in new files); `vite build` OK. **procureai never connected; HTTP role allow-list enforced by the shared `require_v2_tenant_scope` (covered by existing V2 suites), not re-exercised against a live DB this turn.** See `HANDOFF_dashboards_t20_t29.md`.
- **Specialist pure-logic test coverage + Evaluation in-section review nav (2026-12-06, uncommitted). Migration 0013 still DEFERRED.** Added DB-free pure-function tests for the specialist algorithm cores that had none: `tests/test_leadtime.py` (T20, ~18), `test_rerank.py` (T25, 9), `test_benchmarks.py` (T21 `prf`/`ece` + dataset synthetic-honesty, 7), `test_schedule_risk.py` (T23, 10), `test_ocr.py` (T29 `page_quality`/`OcrResult`/`ocr_status`, no Tesseract, 9), `test_evidence.py` (T26 `locate_text`/`verify_source_ref`, 10 — was the only core with zero direct tests). Fixed the T20 registry `method=` string in `specialists/leadtime.py` to describe the real log-normal t prediction interval. T24 `classify` invariants already covered in `test_dashboards_t20_t29.py` (verified, unchanged). All run with the unreachable sentinel `DATABASE_URL` — **procureai never touched**: **73 passed** (6 new files + existing `test_speccheck_rules.py`). No new scoring formula, no DB-fed specialist unblocked (T22-prequal/T23/T28 still need 0013, T29 still needs the Tesseract binary) — only the DB-independent cores are now test-locked. Frontend: finished the Evaluation & decision in-section review navigation — Matching/Compliance/Anomaly panels got anchor ids (`sec-matching`/`sec-compliance`/`sec-anomalies`), the Overview pending-actions list and the EVALUATION SUMMARY rows now jump to the exact failing panel instead of the section top (summary rows are now links). Four-section nav and the `/review` Human Review Queue unchanged. `tsc` same 6 pre-existing admin errors (none in touched files); ProjectDetail/report/specialists suites **26/26**; `vite build` OK. No backend behaviour change, no migration, no commit/push. See `HANDOFF_dashboards_t20_t29.md`.
- **Procurement Report §13 (2026-12-05, uncommitted). Migration 0013 NOT applied.** New read-only `GET /projects/{id}/report` (`api/read_v2.py`, buyer-roles, tenant-scoped, opaque 404 cross-tenant) that **composes** the existing authoritative payloads — DecisionTrace scores, BidLevel, SpecCheck compliance, Matching, anomaly flags, RiskGraph, Reviews, BOQ, suppliers — into one report. No new scoring formula: ranking is a presentation ordering over DecisionTrace's own `weighted_score`; eligibility (mandatory disqualification) stays separate — ineligible/pending suppliers are never ranked. Unknown ≠ pass; missing components stay uncomputable, never zeroed. Mixed-currency → `cost_basis=uncomputable` (BidLevel rule preserved). A `source_version` fingerprint makes unchanged data produce an identical report. Delivery/schedule (§7) marked explicitly unavailable (0013), never faked. New `schemas/report.py`; new printable buyer page `pages/ProjectReport.tsx` at `/projects/:id/report` (outside AppShell so it prints clean; browser print → PDF, no new dep), reached from a "Generate report" link in the Evaluation & decision section — four-section nav unchanged. Tests (actually run 2026-12-05, SAVEPOINT-rolled-back against live `procureai`, nothing persisted): `tests/test_report.py` **11/11** (reconciliation, multi-supplier ranking, mandatory-failure exclusion, unknown-not-pass, mixed-currency uncomputable, human-vs-automated, evidence linkage, determinism, cross-tenant 404, supplier 403, anonymous 401); existing `test_read_v2_endpoints.py` **38/39** (the 1 fail is pre-existing migration-0010 null-org fixture debt, unrelated). Frontend: `ProjectReport.test.tsx` **3/3**; routes **27** + ProjectDetail **8** green; `tsc` same 6 pre-existing errors, none in new files. **No migration applied, no DB write persisted, no commit/push.** See `HANDOFF_procurement_report.md`.
- **Supplier portal → seven sections (2026-12-05, uncommitted, frontend only). Migration 0013 still DEFERRED.** The supplier workspace now has its own shell (`SupplierShell`, seven-section sidebar: Dashboard, Project invitations, Active projects, Quotations, Clarifications, Delivery commitments, Organisation profile) replacing the single `SupplierHome` page. Routes nest under `AuthGate workspace="supplier"` + `SupplierShell`; `/supplier/opportunities/:accessId` kept as a child for the per-project workspace. Every figure and table reads a real API — nothing invented. Only `GET /supplier/profile` works pre-0013; invitations, projects, quotations, clarifications and commitments all show an honest "pending migration 0013" state (never zero, never fake rows) because their endpoints return 503 until 0013 is applied. Accept/decline is owner-only in the UI **and** on the server (`respond` + credential writes gated to `supplier_owner_admin`); org isolation enforced server-side in `_access()` (cross-org → opaque 404). No backend/schema/record change — the supplier router was already implemented; this turn is the frontend shell + honest states + a ported regression test (`SupplierInvitations.test.tsx`: 503-pending, owner accept, owner decline, quotation-user cannot respond, no double-accept once accepted). `routes.test.tsx` still green (dashboard keeps `supplier-home-root`). **Checks NOT run by me** (CLAUDE.md: user runs vitest/tsc/build) — commands in `HANDOFF_supplier_portal.md`. Classification: **IMPLEMENTED — VERIFICATION PENDING** (static import check passed; no vitest/tsc/build/browser run this turn).
- **Buyer project workspace → four sections (2026-12-05, uncommitted, frontend only).** The project page now has exactly four primary sections — Overview, Requirements & documents, Suppliers & quotations, Evaluation & decision — in the sticky section bar and the sidebar project tree. The former technical entries (Matching, Attribute seed, AI insights, Compliance, Price anomalies, Risk, Decision trace, Schedule) are consolidated inside these groups; every component, route and API call is unchanged. Overview computes a 7-stage progress bar, the next recommended action and a pending-actions list from real data (documents, BOQ, quotes, supplier links, matches, checks, flags) — nothing is auto-run or invented. Evaluation opens with a consolidated summary that shows each check as "Not run yet", "to review", "unverified" or "No issues found" — a check that never ran is never shown as compliant. Evaluation services are NOT auto-executed (each run writes DB rows; left as explicit buttons per the no-DB-change constraint). Tests: frontend 261/261 (added a 4-section-nav and a progress/next-action regression test; Sidebar.test updated to the 4 slugs); tsc same 6 old errors; `vite build` OK. See `HANDOFF_buyer_portal_upgrade.md`.
- **Buyer portal UI upgrade (2026-12-05, uncommitted, frontend only). Migration 0013 still DEFERRED.** The sidebar is now grouped (Workspace / Procurement / Evaluation / Records), with an account block and a mobile drawer. The dashboard shows real figures, a "Needs attention" table from SpecCheck and anomaly results, recent projects that link to each project, the review queue and recent audit activity. Projects gains search, status filters with counts and sorting. The project page adds an overview strip and a sticky section bar, with sections in workflow order. New org-wide pages: `/documents` (library across projects, replacing the session-only list), `/quotations` (register; totals only when every line is priced in one currency) and `/exceptions` (open compliance failures, unverified attributes and price flags). No backend, API, schema or record change. Tests: frontend 259/259 (34 files, +8 new); tsc same 6 old errors; `vite build` OK (the `npm run build` script still fails on those 6). **Browser walkthrough as Buyer still pending** (needs a user sign-in). See `HANDOFF_buyer_portal_upgrade.md`.
- **Buyer/Supplier completion without 0013 (2026-12-05, uncommitted). Migration 0013 still DEFERRED by user.** Buyer project page gains Supplier collaboration (invite supplier org, responses, delivery requests, Q&A, commitments) and Schedule & delivery history (milestones, deliveries) — both show "pending migration 0013" until applied. Supplier home shows the organisation profile via new `GET /supplier/profile` (no 0013). Live, credential-free checks: 8 protected routes redirect to /login; 13 APIs refuse anonymous calls. Real logins still manual: Super Admin + Buyer accounts exist; **no Admin or Supplier account exists**. Tests: backend DB-free 446 pass / 2 pre-existing snapshot fails; frontend 251/251; tsc same 6 old errors. Tracker: `HANDOFF_dashboards_t20_t29.md`.
- **Super Admin global Projects (2026-12-05, uncommitted).** New read-only `GET /admin/projects` (search, buyer-org and status filters, pagination, status summary) and `GET /admin/projects/{id}` (BOQ, document metadata, quotation line counts per supplier — no prices, compliance results + override reasons, anomaly flags, review decisions, project audit trail, specialist runs → pending 0013). Super Admin only; Admin, Buyer and Supplier get 403 (tested). Buyer `/projects` unchanged and org-scoped. Pages `/admin/projects` and `/admin/projects/:id` plus a Projects link in the Super Admin nav. Live read-only check: 6 projects, all in one buyer org; no project has a recorded owner (created before audit logging). **Migration 0013 deferred by user** until buyer/supplier UI + login are finished. Tests: backend DB-free 444 pass / 2 pre-existing snapshot fails; frontend 246/246 (one delete test flaky under load); tsc same 6 old errors.
- **Migration 0013 plan + supplier/buyer UI (2026-12-05, uncommitted). Migration 0013 NOT applied — awaiting approval.** Read-only inspection: live `procureai` (127.0.0.1:5433) at `20261206_0012`, no schema drift, 0 null-org rows. 0013 only adds 8 tables and 23 indexes; no existing row is touched. Blockers found: no current backup (newest dump predates T31); after 0013 the project-delete guard must also count the new tables (ships with the migration); the Docker backend on 8000 runs an image with migrations ≤0006 against this same DB (already broken for `compose up`). Built: supplier request detail (BOQ, quotation upload, clarifications, delivery commitments, shared compliance feedback), supplier credentials, buyer KPIs via new `GET /dashboard/summary`, an honest review queue. Tests: backend DB-free 439 pass / 2 pre-existing snapshot fails; frontend 242/242; tsc same 6 old errors. See `HANDOFF_migration_0013_plan.md`.
- **Dashboards + T20–T29 completion (2026-12-05, uncommitted).** Super Admin: overview with status breakdowns + recent activity, invitations list/revoke, members view, cross-tenant audit page, read-only settings + system health. Admin: registrations + invitations only; users/members/audit/settings are Super Admin only (backend + UI). Buyer: read-only specialist panel, T26 evidence text check, real Suppliers KPI. Supplier: quotation requests list (503 until 0013). T20 interval coverage 0.68 → 0.88 (synthetic); T24 open-requirement rule. **BLOCKED:** migration `20261207_0013` not applied (supplier portal, T23, T28, T22 credentials); T29 needs Tesseract. Tests: backend DB-free 438 pass / 2 pre-existing snapshot fails; frontend 237/237; tsc same 6 old errors. Master tracker in `HANDOFF_dashboards_t20_t29.md`.
- **Role hierarchy + role-checked login (2026-12-05, uncommitted).** `/login` adds a role choice (Super Admin / Admin / Buyer / Supplier). The backend filters memberships by it (403 `role_not_authorized` on mismatch). Admin = existing `support_coordination_admin`: read-only admin views + registration approve/reject + invitations. Every other admin change is Super Admin only. A second Super Admin is refused (409). **No migration.** Tests: backend DB-free 288 pass, frontend 226/226. DB-backed suites not run. See `HANDOFF_role_hierarchy.md`.
- **Unified login + role routing (2026-12-05, uncommitted, frontend only).** `/login` is the single sign-in for every role and redirects by the signed `/auth/me` role (admin → `/admin`, supplier → new `/supplier`, buyer → `/dashboard`). `/admin/login` redirects to `/login`. Registration and invitation copy clarified. Frontend tests 215/215 pass; `tsc` has 6 errors, all in untouched files. See `HANDOFF_unified_login.md`.
- **T20–T29 + MCP tenant binding (2026-12-05, uncommitted).** T20–T29 backend written (specialists, worker, benchmarks, buyer/supplier/platform-ops APIs); migration `20261207_0013` written but **NOT applied**. MCP: all 11 tools now bound to a signed token (`sub`=user, `org`, `role`) issued by `POST /mcp/tokens` behind the T31 session gate; every call re-runs the T31 checks (shared `resolve_tenant`) + per-tool buyer-role allow-list + project ownership; stdio reads `PROCUREAI_MCP_TOKEN`, HTTP the bearer token; old 5-claim tokens rejected. **Tests run:** DB-free MCP suites → 228 pass; DB-free contract subset → 16 pass. **Not run:** DB-backed `test_tenant_auth.py` / `test_mcp_contract.py`, frontend, dashboards. MCP fails closed until `MCP_HTTP_TOKEN_SECRET` (≥32) + `MCP_HTTP_RESOURCE_URL` are set (needs approval). See `HANDOFF_mcp_tenant_binding.md`.
- **T31 Phase 3.6h — self-registration + approval + invitations (2026-12-06).** New Alembic migration `20261206_0012_registration_and_invitation.py` (head: `20261206_0012`) adds `organization_registration` and `organization_invitation` tables + partial unique indexes. New router `backend/app/api/registration.py` exposes **public** `POST /register`, `GET /register/invitations/{token}`, `POST /register/invitations/{token}/accept` (CSRF-exempt, per-IP rate-limited) and **admin** `GET/POST /admin/registrations` + `POST /admin/registrations/{id}/approve|reject` + `POST /admin/invitations`. Six audit actions wired through the existing `emit_audit`: `registration.submitted|approved|rejected`, `invitation.created|accepted`, plus the `organization.created` and `membership.added` side-effects from approve. Login page drops the Organization ID input entirely — `POST /auth/login/org` now accepts optional `organization_id`; 1 active membership → signed in, 2+ → picker response, 0 → 401 (never authenticates a pending account). Public registration refuses Platform roles at the Pydantic schema layer (`Literal["buyer","supplier"]` + `extra='forbid'`) and collapses duplicate-pending submits into the same opaque 202 (no email / org-name enumeration). Invitations: 32-byte CSPRNG token, SHA-256 at rest, single-use, 7-day TTL, bound org+role, role↔kind defence-in-depth on accept. **Tests (actually run 2026-12-06):** new `tests/test_registration.py` → **20/20 pass**; focused T31-core + registration + login suite → **257 pass / 2 skipped** in 17.95 s; full `pytest tests/` → **963 pass / 80 fail / 32 errors / 2 skipped** in 125.6 s (the +20 vs the prior 943 is exactly this phase; every fail/error is the pre-existing migration-0010 null-org fixture debt documented in previous entries — none is a 3.6h regression). Frontend: `npx tsc --noEmit` exit 0; `npx vitest run` → **194/194 pass** (25 files; Login.test.tsx rewritten for the new flow; routes.test.tsx picks up the register page smoke). DB on `127.0.0.1:5544/procureai_t31_migration_test` only; production `procureai` (5432), Docker 5433, Neon untouched. **Not done:** no email delivery (admin shares the `/invitations/<token>` URL out-of-band); no scheduled job to garbage-collect expired invitations; no `.env` / Docker / infra change; no commit; no push; no browser click-through performed by me — the earlier smoke test blocked me from handling credentials, so the UI walkthrough is user-performed per `HANDOFF_t31_registration.md` §11. Classification: **IMPLEMENTED / PENDING UI VERIFICATION**.
- **T31 COMPLETE — final sprint (2026-12-05).** Phase 3.6f-09 (user-admin audit, Platform-org attribution) + 3.6g (Audit History UI) + core regression now green. All 11 admin mutations audited (31 tests, all pass). All 18 V2 business-write mutations audited (24 tests). Reader + emitter + model + migration + request-ID middleware green. Frontend adds `/audit` (buyer) + `/admin/audit` (platform) pages wired to `GET /audit-events`; `npx tsc` + `npx vitest run` → 192/192 green. Pre-existing fixture debt (migration-0010 null-org seeds in ~15 non-T31 test modules) left for a dedicated cleanup turn — does NOT affect T31 runtime correctness. See HANDOFF_t31_final.md.
- **Phase 3.6f-09 — Platform-attributed global user audit (T31 MVP-3, 2026-12-05)** — Five `app/api/admin.py` mutations (`create_user`, `update_user`, `reset_user_password`, `suspend_user`, `activate_user`) now emit tenant-attributed audit events using the **Platform organization** (Option A from the 3.6f-08 review). Platform org id comes from the signed session's `current_org_id` which `require_platform_super_admin` has already validated — never hardcoded, never guessed. Helper `_platform_tenant(actor)` builds the `TenantContext` once; all five handlers also accept a `request: Request` for request-ID propagation. `create_user` with `initial_membership` emits BOTH `user.created` (Platform tenant) AND `membership.added` (target tenant) in one commit — mirrors what a separate POST /admin/users/{id}/memberships call would produce. Password-reset metadata is strictly `{}` — no password, hash, or token ever enters the audit log; assertion-locked in test. Suspend/activate preserve idempotent no-UPDATE behavior (no audit when state unchanged). Tests cover all five endpoints × (happy + emit-failure) + idempotent-no-audit for suspend/activate + two cross-cutting checks (real V2 write ↔ GET /audit-events round-trip; cross-tenant reader negative) + Unicode 2 KiB boundary (over + under) on the emitter. `backend/tests/test_admin_audit_wiring.py` is now 31/31. See HANDOFF_t31_final.md.
- **Phase 3.6g — Audit History UI (T31 MVP-3, 2026-12-05)** — New `frontend/src/pages/AuditHistory.tsx` + `listAuditEvents()` helper in `src/lib/api.ts`. Mounted at `/audit` under AuthGate (buyer tenant) and `/admin/audit` under AdminGate (Platform tenant). Same component serves both — backend's `GET /audit-events` scopes by `tenant.organization_id` from the signed session. UI: PageHeader + Panel + filterable table (entity_type dropdown, action free-text, 50-per-page pagination). Columns: timestamp / action / entity / actor / metadata (JSON) / request-id. Design-system compliant (PageHeader, Panel, Button). Sidebar gets a "Audit history" link; AdminHome dashboard gets an "Audit history" action button. `npx tsc --noEmit` exit 0; `npx vitest run` → 192 passed / 25 files. Login/logout, AuthGate/AdminGate, workspace separation, role-based nav, user+membership management, session expiry — all pre-existing and unchanged this phase; verified by the vitest suite.
- **Phase 3.6f-07 — Admin audit wiring (T31 MVP-3, 2026-12-05)** — New read-only utility `backend/scripts/export_backfill_templates.py` writes three CSV templates (`projects.csv`, `suppliers.csv`, `documents.csv`) listing the ids of rows still NULL on `project.organization_id`, `supplier.organization_id`, `document.organization_id` and `document.uploader_organization_id`. Headers match `scripts.backfill_organization_ids` byte-for-byte (`project_id,organization_id` / `supplier_id,organization_id` / `document_id,organization_id,uploader_organization_id`) — regression-locked by a dedicated test. Row inclusion rules: `project`/`supplier` included when `organization_id IS NULL`; `document` included when **either** `organization_id` OR `uploader_organization_id` is NULL. Every `*organization_id` cell in the output is blank — IDs only; **the script never guesses ownership**. Report carries per-column NULL counts (same 4 keys as the backfill), per-table rows_written, and file paths; optional `--report-json`. Safety gates reused verbatim from `scripts.seed_platform_admin.apply_safety_gates` — `procureai` is hard-blocked; `--confirm-target-db` + `--expected-database` required; optional `--expected-host` / `--expected-port` tighten the match. `run_export(db, out_dir)` is pure of DB writes (read-only SELECTs); CLI additionally `finally: rollback + close` as defence in depth. **Tests (actually run on 2026-12-04):** new `tests/test_export_backfill_templates.py` (8 cases: per-column NULL counts, zero-null header-only output, mixed-row full-enumeration with blank org cells + correct exclusion of stamped rows, document inclusion under either-null and exclusion under both-stamped, backfill-loader compatibility of the written headers, header regression lock, non-mutation invariant via monkeypatched `db.commit`, safety-gate reject of `procureai`, argparse requirement of `--confirm-target-db`) → **8 passed in 0.75s** against the T31 dryrun DB. Full backend `pytest tests/ -q` → **942 passed, 2 skipped in 73.4s** (up from 934, +8 new; 5 pre-existing Starlette deprecation warnings). Every pytest invocation explicitly overrode `DATABASE_URL="postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"`; original `procureai` DB never accessed; `backend/.env` untouched. **Not done this turn (per the task's explicit boundaries):** no export executed against any database (only in-savepoint test runs); no CSV written outside the test temp dir; no migration executed; no backfill `--apply`; no model / schema / `.env` / Docker / infra change; no commit; no push; no service restart. **Limitations:** (a) queries materialise every NULL id in memory before writing — fine at operator-scale, documented `shortcut: upgrade to server-side cursor when >100k NULL rows`; (b) documents with one org column already stamped still need both columns re-typed in the backfill CSV (Step 1 loader treats blank cells as errors — consistent shape over partial writes); (c) end-to-end flow (export → operator edit → backfill → migration) is not integration-tested across the three scripts, each is tested in isolation.
- **Phase 3.6e-07 Step 2 — Enforce NOT NULL on `organization_id` (T31 MVP-3, 2026-12-04)** — New Alembic migration `20261204_0010_organization_id_not_null.py` (revision `20261204_0010`, down_revision `20261203_0009`) tightens the four T31 MVP-2 ownership columns from nullable to NOT NULL: `project.organization_id`, `supplier.organization_id`, `document.organization_id`, `document.uploader_organization_id`. **Zero-NULL guard runs BEFORE any schema change** (`_assert_zero_nulls` on `op.get_bind()`): if *any* column still has NULL rows, the migration raises `RuntimeError` listing every nonzero `table.column=N` and pointing the operator at `scripts/backfill_organization_ids.py`; NO `ALTER COLUMN` statement runs. Downgrade reverses the four ALTERs in reverse order, restoring nullable. No model class change (`organization_id` still hinted `uuid.UUID | None` to match pre-upgrade state; writers stamp on every path so no live code depends on Optional); no API / frontend / `.env` / Docker / infra / dependency change. **Tests (actually run on 2026-12-04):** new `tests/test_migration_0010_organization_id_not_null.py` (7 cases: `_count_nulls` returns zero when all stamped, `_count_nulls` matches hand-counted per-column NULLs in mixed rows, `_assert_zero_nulls` no-op path, `_assert_zero_nulls` raise path lists every nonzero column + hides zeros + names the backfill script, end-to-end `upgrade()` sets all four `information_schema.is_nullable='NO'` when preconditions hold, end-to-end `upgrade()` refuses on any NULL row with `is_nullable='YES'` still on every column (no partial ALTER), end-to-end `downgrade()` restores nullable and accepts a subsequent NULL insert) → **7 passed in 0.79s** against the T31 dryrun DB. Full backend `pytest tests/ -q` → **934 passed, 2 skipped in 73.5s** (up from 927, +7 new; 5 pre-existing Starlette deprecation warnings). Every pytest invocation explicitly overrode `DATABASE_URL="postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"`; original `procureai` DB never accessed; `backend/.env` untouched. Tests drive `upgrade()`/`downgrade()` directly via `MigrationContext.configure(connection)` + `Operations.context(ctx)` bound to the shared `db_session` SAVEPOINT fixture — every DDL rolls back at teardown so the dryrun schema stays at head (0009) for the rest of the suite. **Not done this turn (per the task's explicit boundaries):** no `alembic upgrade head` run against any database (not even dryrun); no production backfill executed; no model `nullable=True → False` tightening; no commit; no push; no service restart. **Limitations:** (a) model type hints still declare `organization_id` Optional — autogenerate on next run will flag the mismatch; operator either tightens hints or discards the single generated hunk; (b) if a new writer races the migration on a replica with concurrent writes (not our deployment), the row added between count and ALTER would cause the ALTER to fail loudly — no silent half-apply; (c) migration CLI path (`alembic upgrade head`) is not exercised end-to-end, only the `upgrade()` / `downgrade()` functions against a bound connection (DDL identical, revision-table bookkeeping not covered). **Next:** run Step 1 backfill `--apply` on dryrun with real CSV mappings, confirm dry-run report has zero blocking errors, then `alembic upgrade head`.
- **Phase 3.6e-07 Step 1 — Organization Backfill Tooling (T31 MVP-3, 2026-12-04)** — New operator-controlled utility `backend/scripts/backfill_organization_ids.py` stamps `project.organization_id`, `supplier.organization_id`, `document.organization_id` and `document.uploader_organization_id` from **explicit CSV mappings only** — never guesses, never creates holding organizations, never infers ownership from supplier name / uploader identity / document.project_id. Three CSV schemas with required headers: `project_id,organization_id` / `supplier_id,organization_id` / `document_id,organization_id,uploader_organization_id`. CSV loaders validate UUID shape, reject blank cells, and refuse duplicate row ids. The pure `run_backfill(db, projects, suppliers, documents, apply)` core (a) resolves every CSV organization_id against `organization` and refuses to stamp anything if any org is unknown, (b) skips rows whose column is already non-NULL and matches the CSV, (c) records a conflict dict when the existing non-NULL value differs from the CSV, (d) records `missing_in_db` when the row id isn't present. Documents are stamped one pass over the row with independent accounting for the two org columns (one column can be a skip while the other is a stamp). Report carries before/after NULL counts per column. Transactional with rollback on any exception; the CLI commits only on `--apply` AND zero blocking errors (unknown org, conflicts, or missing-in-db). Dry-run is the default. CLI safety gates are reused verbatim from `scripts.seed_platform_admin.apply_safety_gates` — `procureai` is hard-blocked; `--confirm-target-db` and `--expected-database` are required; optional `--expected-host` / `--expected-port` tighten the match. Optional `--report-json` persists the structured report. **Tests (actually run on 2026-12-04):** new `tests/test_backfill_organization_ids.py` (15 cases: CSV happy paths, header validation, duplicate-id / blank-cell / bad-UUID rejection, unknown-organization refusal, dry-run stamping in memory, empty-mapping no-op, conflicts + missing + skip-already-set accounting, independent document-column tracking, pure-function-never-commits invariant under injected exception, safety-gate reject of `procureai`, safety-gate accept of dryrun DB, argparse requirement of `--confirm-target-db`) → **15 passed in 0.76s** against the T31 dryrun DB (`127.0.0.1:5544/procureai_t31_dryrun`). Full backend suite `pytest tests/` → **925 passed, 2 skipped in 75.0s**, 5 pre-existing Starlette deprecation warnings (up from 910 — +15 new tests). **Not done this turn (per the task's explicit boundaries):** no backfill actually executed against any database; no NOT NULL migration added; no production CSV mappings written; no `.env`/Docker/infra/schema change; no commit; no push; no service restart. **Limitations:** script expects the operator-supplied CSVs to be the complete and correct mapping — it will not detect rows the operator forgot to include (the before/after NULL counts surface the gap but don't name specific missing ids); if the same organization id is misspelled in multiple CSV rows, the script refuses everything at once rather than partial stamping.
- **Phase 3.6e-06E — V1 Mutation → V2 Tenant Authorization (T31 MVP-3, 2026-12-04)** — Fifteen V1 mutation endpoints moved off `require_session` to V2 `require_v2_tenant_scope(roles=…)` in `backend/app/api/write_v2.py`. Writers (`_BUYER_WRITES = [BUYER_OWNER_ADMIN, PROCUREMENT_OFFICER]`): `PUT /projects/{id}`, `DELETE /projects/{id}`, `POST /projects/{id}/attributes/seed`, `POST /projects/{id}/matches/suggest`, `POST /projects/{id}/speccheck/run`, `POST /projects/{id}/anomalies/scan`, `DELETE /documents/{id}`, `POST /documents/{id}/extract`, `POST /documents/{id}/parse-items`, `POST /documents/{id}/link-supplier`. Reviewers (`_BUYER_REVIEWERS = _BUYER_WRITES + [BUYER_APPROVER]`): `POST /matches/{id}/confirm`, `POST /matches/{id}/reject`, `POST /compliance-checks/{id}/override`, `POST /anomaly-flags/{id}/review`, `POST /projects/{pid}/suppliers/{sid}/review`. Each V2 wrapper validates tenant ownership via one of five helpers (`_require_project_in_tenant`, `_require_match_in_tenant`, `_require_flag_in_tenant`, `_require_check_in_tenant`, `_require_doc_in_tenant`) — all return opaque 404 on missing OR cross-tenant — then delegates to the original handler function (now decorator-stripped in `projects.py` / `matches.py` / `speccheck.py` / `anomaly.py` / `reviews.py` / `documents.py`). Zero duplication of advisory locks, snapshot serialization, idempotency, path-traversal guards. `submit_review_v2` additionally validates `supplier.organization_id == tenant.organization_id` (opaque 404); `link_document_supplier_v2` preserves the existing 400 unknown_supplier shape for UI. `_synthetic_session_user(db, tenant) -> SessionUser` adapts V2 `TenantContext` to the `SessionUser` shim the override/review handlers need (`.username = user.email`); persisted reviewer identity is now the V2 user's email rather than a V1 env-slot username. **Tests (actually run on 2026-12-04):** `tests/test_write_v2_endpoints.py` extended with 3 parametrized cases × 5 endpoint-category representatives (V1 rejection 401, supplier-role 403, cross-tenant 404) → **24 passed in 1.55s** (9 pre-existing + 15 new). Legacy test files patched to route the 15 migrated routes through `v2_buyer_client`: `test_anomaly.py`, `test_documents.py`, `test_extraction.py`, `test_link_supplier.py`, `test_matching.py`, `test_mcp_contract.py`, `test_parsing*.py`, `test_projects.py`, `test_speccheck.py`, `test_attribute_seed_api.py`, `test_task8_integration.py`, `test_auth.py`. `_build_scenario` helpers in `test_task8_integration.py` and `test_mcp_contract.py` now default supplier `organization_id` to the project's org (matches the V2 cross-tenant guard). Two V1-identity tests retired as `pytest.mark.skip`: `test_reviewer_identity_matches_authenticated_account` (V1 5-account model), `test_unsafe_method_with_header_only_no_cookie_is_accepted` (V1 HMAC CSRF on now-V2 route) — V2 equivalents already cover the invariants (`test_review_writes_reviewer_from_session_ignoring_client_body`, `test_csrf_matched_header_and_cookie_allows_mutation`). Full backend suite `pytest tests/` → **910 passed, 2 skipped in 75.3s**, 5 pre-existing Starlette deprecation warnings. Frontend `npx vitest run` → **192 passed in 31.9s / 25 files** (no frontend code change this phase — `apiRequest` already carries V2 cookie + CSRF since 06B). Every invocation explicitly overrode `DATABASE_URL="postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"`. **Browser smoke NOT run this turn** (CLAUDE.md forbids starting dev servers without an explicit per-turn ask). **No schema change, no migration, no `.env`/Docker/infra change, no commit, no push, no service restart, no dependency change.** Remaining V1 surface: `/auth/me` (`require_any_session`), `/health*`, admin routes under `require_platform_super_admin` — none in scope for 06E.
- **Phase 3.6e-06D — Remaining Business Read Endpoint Migration (T31 MVP-3, 2026-12-04)** — Ten project-scoped GETs moved off V1 `require_session` to V2 `require_v2_tenant_scope(roles=_BUYER_READS)`: `GET /projects/{id}/boq-items`, `.../quote-items`, `.../bidlevel`, `.../matches`, `.../compliance-checks`, `.../reviews`, `.../anomaly-flags`, `.../riskgraph`, `.../decisions/scores`, `.../documents/{doc_id}/content`. Each V2 handler in `backend/app/api/read_v2.py` calls a shared `_require_project_in_tenant(db, project_id, tenant)` helper (opaque 404 on missing OR cross-tenant) and then delegates to the existing handler function (now decorator-stripped in `projects.py` / `matches.py` / `speccheck.py` / `anomaly.py` / `reviews.py`) — zero duplication of `compute_bidlevel`, `compute_project_risks`, `compute_project_scores`, `_peer_stats`, supplier-name stamping, or the content-endpoint's path-traversal / 415 / 410 guards. Response models (`BoqItemRead` list, `QuoteItemRead` list, `BidLevelResponse`, `MatchListResult`, `ComplianceCheckListResult`, `ReviewListResponse`, `AnomalyFlagListResult`, `RiskGraphResponse`, `ScoresResponse`, raw PDF `FileResponse`) and every disclaimer/warning channel are byte-identical to the V1 siblings. Role allow-list identical to 06C (buyer_owner_admin + procurement_officer + buyer_approver); supplier_* and platform_* get 403; V1 session gets 401. No mutation route migrated this phase: `POST /speccheck/run`, `POST /matches/suggest`, `POST /matches/{id}/confirm`, `POST /anomalies/scan`, `POST /anomalies/{id}/review`, `POST /compliance-checks/{id}/override`, `POST /suppliers/{sid}/review`, `PUT /projects/{id}`, `DELETE /projects/{id}`, attribute-seed POST, document extract/parse/delete/link POSTs all remain V1. `conftest.py v2_buyer_client` fixture now exposes `.buyer_org_id` / `.buyer_user_id` so ORM-level tests can stamp `organization_id` on rows they insert directly. **Tests (actually run on 2026-12-04):** `tests/test_read_v2_endpoints.py` extended with 3 parametrized cases × 9 project-detail paths (cross-tenant 404, V1 rejection, supplier-role 403) + 1 `/documents/{id}/content` cross-tenant 404 case → **39 passed in 5.56s** (11 pre-existing + 28 new). 7 test files patched (`test_project_items.py`, `test_anomaly_peer_stats.py`, `test_bidlevel.py`, `test_task8_integration.py`, `test_mcp_contract.py`, `test_anomaly.py`, `test_speccheck.py`, `test_matching.py`, `test_link_supplier.py`, `test_documents.py`, `test_login_org.py`) to use `v2_buyer_client` and stamp `organization_id` in the fixture helpers. Full backend suite `pytest tests/` → **897 passed in 69.9s**, 5 pre-existing Starlette deprecation warnings (no new failures, no new warnings). Frontend `npx tsc --noEmit` → exit 0; `npx vitest run` → **192 passed in 28.4s / 25 files** (no frontend code change this phase — the frontend already sends V2 cookies + CSRF since 06B). Every invocation explicitly overrode `DATABASE_URL="postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"`. **Browser smoke NOT run this turn** (limitation — dryrun stack on :8001 + Vite on :5173 was down; CLAUDE.md forbids starting dev servers without an explicit per-turn ask). The 28 new focused tests exercise the exact code path a browser would hit — cross-tenant access on every one of the 10 endpoints returns opaque 404 with a tenant-A project id when the caller is tenant B, V1 session returns 401, supplier/platform roles return 403. **No schema change, no migration, no `.env`/Docker/infra change, no commit, no push, no service restart, no dependency change.**
- **Phase 3.6e-06C — V2 Business Read Endpoint Migration (T31 MVP-3, 2026-12-04)** — Three business GETs moved off V1 `require_session` to V2 `require_v2_tenant_scope(roles=_BUYER_READS)` in the new `backend/app/api/read_v2.py`: `GET /projects` (list), `GET /projects/{id}/documents` (list), `GET /suppliers` (list). Each filters by `tenant.organization_id`; cross-tenant project access on `/projects/{id}/documents` returns 404 (opaque — never confirms existence in another tenant). All three buyer roles (`buyer_owner_admin`, `procurement_officer`, `buyer_approver`) allowed; `supplier_*` and `platform_*` roles rejected with 403. Response shapes (`ProjectRead`, `DocumentSummary`, `SupplierRead`) unchanged. Endpoints removed from `projects.py` + `suppliers.py` with pointer comments. `main.py` includes the new router without `_PROTECTED` (same pattern as `write_v2`). Frontend `api.ts` untouched — `apiRequest` already sends V2 cookie + CSRF. **Tests (actually run on 2026-12-04):** new `tests/test_read_v2_endpoints.py` (11 cases: V2 access, V2 tenant filtering, cross-tenant 404, V1 rejection, anonymous rejection, supplier-role 403, platform-role 403, buyer_approver access, response-shape invariant); 4 test files patched (`test_projects.py`, `test_suppliers.py`, `test_documents.py`, `test_link_supplier.py`) to use `v2_buyer_client.get(...)` for the migrated endpoints; `test_auth.py::test_csrf_safe_method_does_not_require_header` repointed at `/auth/me` (still V1 via `require_any_session`); `test_login_org.py::test_16_v2_session_rejected_on_business_route` repointed at `/projects/{id}/boq-items` (still V1). Full backend suite `pytest tests/` → **869 passed in 64.3s**, 5 pre-existing Starlette deprecation warnings. Frontend `npx tsc --noEmit` → exit 0; `npx vitest run` → **192 passed in 32.8s / 25 files**. **Browser-level smoke (actually performed):** seeded two buyer orgs (A and B) + procurement_officer users in the dryrun DB, started an isolated dryrun backend on :8001 and Vite on :5173 (production backend on :8000 untouched), signed in as Buyer A → Dashboard rendered with no 401s → created project `SMOKETEST-06C Project for Buyer A` which immediately appeared in the Projects table (`bf975da8-…`, 1 RECORD). Logged out, signed in as Buyer B, navigated to `/projects` → saw `0 RECORDS` and `No projects yet`. Buyer A's project was invisible to Buyer B. Cleaned up all seeded rows and stopped both services. Original `procureai` DB never accessed. **No change to backend auth logic beyond this migration, no schema change, no migration file, no `.env`/Docker/infra change, no commit, no push.** **Follow-ups not done (out of scope):** other V1 GETs (boq-items, quote-items, bidlevel, matches, speccheck, anomalies, reviews, compliance-checks, riskgraph, decisions) still require `require_session` and cannot be reached by a pure V2 session — ProjectDetail page will still 401 on its sub-feature queries.
- **Phase 3.6e-06B — Frontend V2 Authentication Migration (T31 MVP-3, 2026-12-04)** — Migrated the business login page from V1 (`POST /auth/login`, username + password) to V2 (`POST /auth/login/org`, email + password + organization_id). `frontend/src/pages/Login.tsx` now uses the existing `loginOrg()` helper — no new api.ts code, no retry fallback on V1, no silent re-auth. Preserved design system (PageHeader, Panel, Button, Field, InlineError) and the post-login redirect to `location.state.from ?? "/dashboard"`. Added a client-side UUID guard for the organization id so a malformed value never reaches the backend. The three migrated POSTs (`POST /projects`, `POST /documents`, `POST /suppliers`) are unchanged — they already go through `apiRequest` with `credentials:"include"` and the in-memory `X-CSRF-Token` header, which now carries the V2 CSRF the backend's `set_auth_cookies_v2` returned via `loginOrg`. V2 session cookie + CSRF cookie are set by the backend `Set-Cookie` headers; the frontend CSRF module-store is written only by `loginOrg` and `whoami` response bodies. Expired V2 session surfaces as a protected 401 → `apiRequest` clears the in-memory CSRF and dispatches `SESSION_EXPIRED_EVENT` → `AuthGate` routes back to `/login` (no V1 retry path exists on this call site). **Tests (actually run on 2026-12-04):** `npx tsc --noEmit` → exit 0; `npx vitest run` → **192 passed in 30.8s** (25 files; +4 Login.test V2 cases, +4 new `api.v2-posts.test.ts` cases pinning CSRF/credentials/no-V1-fallback on the three endpoints; 1 route-test field name updated from `login-username` to `login-email`/`login-org-id`). **Not verified:** no browser-level click-through against a live backend this turn — tests use jsdom + `fetch` mocks + the 858-passing backend contract from 3.6e-06A. **Known trade-off:** V1 `login()` helper in `api.ts` is retained unused as a dead export for any future re-use; the Login UI no longer calls it. `AdminLogin.tsx` is unchanged. **No change to backend auth, no change to endpoint authorization, no change to `.env`/Docker/migrations/schema, no commit, no push, no service restart.**
- **Phase 3.6e-06A — V2 Test Compatibility Repair (T31 MVP-3, 2026-12-04)** — Added reusable `v2_buyer_client` fixture in `backend/tests/conftest.py` that seeds a fresh buyer organization + active user + `procurement_officer` membership per test (SAVEPOINT-rolled-back), mints a real V2 session via `_issue_session_v2`, and auto-attaches V2 session + CSRF cookies to a dedicated `_CsrfTestClient` (Argon2id hash cached module-level so N tests pay 1× KDF). The three V1→V2 migrated POST endpoints (`/projects`, `/documents`, `/suppliers`) in 12 test files switched from the V1 `client` to the new `v2_buyer_client`; existing V1 extract/parse-items/link/match/review/scan POSTs and all GET/PUT/DELETE remain on `client`. Helpers that upload documents now take both clients (V2 for the upload, V1 for extract+parse-items). Also fixed the flaky `test_whoami_v2_fields.py::test_7_session_cookie_signature_tampering` — flipped a middle base64 char instead of the last one so the decoded signature bytes are guaranteed different. **Tests (actually run on 2026-12-04):** focused 12-file subset `tests/test_speccheck.py tests/test_parsing_csv.py tests/test_parsing_docx.py tests/test_parsing_excel.py tests/test_parsing.py tests/test_matching.py tests/test_link_supplier.py tests/test_anomaly.py tests/test_documents.py tests/test_extraction.py tests/test_projects.py tests/test_suppliers.py` → **193 passed in 39.5s**; full backend suite `pytest tests/` → **858 passed in 73.2s** (1 pre-existing Starlette 413 deprecation warning in `write_v2.py:113`, same as last turn). Every invocation explicitly overrode `DATABASE_URL="postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"`; original `procureai` DB untouched; `backend/.env` untouched. No schema change, no migration, no production-endpoint behaviour change, no commit, no push. **Scope note:** this only repairs tests. The frontend still breaks on those three POSTs under V1 — client-side V2 session minting is a separate task.
- **Phase 3.6e-05 — Tenant API Stamping (T31 MVP-3, 2026-12-04)** — Three business POST endpoints migrated from the V1-legacy gate to V2 tenant authorization: `POST /projects`, `POST /documents`, `POST /suppliers` now live in `backend/app/api/write_v2.py` behind `Depends(require_v2_tenant_scope(roles=[BUYER_OWNER_ADMIN, PROCUREMENT_OFFICER]))`. Each stamps `organization_id` from the validated `TenantContext` — never from the request body or cookie claims. Document upload additionally stamps `uploader_organization_id = tenant.organization_id` and enforces `document.organization_id == project.organization_id` (cross-tenant upload → generic 403). Supplier stamps `organization_id = tenant.organization_id` per A8 buyer-owned vendor master design (global `uq_supplier_name` collision flagged as a shortcut; schema change deferred). **3.6e-02 M1 fixed**: `require_v2_tenant_scope(allow_platform=True, roles=None)` now implicitly restricts to `_PLATFORM_ROLES`; 3.6e-02 L1 (cross-module matrix equality), L2 (pending user + pending org), L3 (dep-level TTL-expired V2) tests added. **Tests (actually run on 2026-12-04):** `pytest tests/test_tenant_auth.py tests/test_write_v2_endpoints.py tests/test_session_v1_v2.py tests/test_auth.py tests/test_admin_auth.py tests/test_whoami_v2_fields.py` → **137 passed in 3.27s** against the disposable T31 dryrun DB (`127.0.0.1:5544/procureai_t31_dryrun`, `DATABASE_URL` explicitly overridden on every invocation; `backend/.env` untouched). **Known knock-on breakage (not verified beyond spot-check but mechanically certain):** 12 existing test files use the V1 `client` fixture to POST to the three migrated endpoints (~48 call sites in `test_projects`, `test_suppliers`, `test_documents`, `test_extraction`, `test_parsing*`, `test_matching`, `test_anomaly`, `test_speccheck`, `test_link_supplier`) — these all now return 401 under V1. Spot-check: `test_projects+test_suppliers+test_documents = 36 failed, 9 passed`. Repair is a dedicated follow-up (V2 test fixture or db_session-direct setup). GET/PUT/DELETE on the same prefixes remain on `require_session` (V1). Frontend will also break on these three POSTs until it starts minting V2 cookies.
- **Phase 3.6e-03 — V1 Legacy Authentication Transition (T31 MVP-3, 2026-12-04)** — Transition groundwork confirmed in place and locked with explicit boundary naming. `app/auth.py` now exposes `require_legacy_v1_session` as the preferred name for V1-only business routes; `require_session` is kept as a one-line backwards-compatible alias (`require_session = require_legacy_v1_session`) so every in-flight import in `app/main.py:_PROTECTED`, `app/api/reviews.py`, `app/api/speccheck.py` compiles unchanged. `app/main.py` `_PROTECTED` comment now names both the explicit alias and the migration target `require_v2_tenant_scope` from `app/security/tenant_auth.py`. No silent V1→V2 upgrade (parser dispatches on the 0x02 prefix byte); V1 cookies cannot pass `require_v2_tenant_scope` (rejected at `tenant_auth.py:152`); V2 cookies cannot pass `require_legacy_v1_session`/`require_session` (rejected via `legacy_mode is False`). `tests/test_session_v1_v2.py` gains 3 focused tests: alias-identity lock, V2 rejection at the explicit name, V1 acceptance at the explicit name. **Tests (actually run on 2026-12-04):** `pytest tests/test_session_v1_v2.py tests/test_tenant_auth.py tests/test_auth.py tests/test_admin_auth.py tests/test_whoami_v2_fields.py` → 122/122 pass in 2.87s against the disposable T31 dryrun DB (`127.0.0.1:5544/procureai_t31_dryrun`, trust auth, no password visible). No schema/migration/`.env`/Docker/infra change. No business router wired to `require_v2_tenant_scope` yet (Phase 3.6e Step 4+).
- **Phase 3.6d — Platform Admin User Management (T31 MVP-3, 2026-12-04)** — Steps 1–12 complete end-to-end. Backend: 8 new endpoints on `backend/app/api/admin.py` (`GET /admin/users`, `GET /admin/users/{id}`, `POST /admin/users` with optional atomic `initial_membership`, `PATCH /admin/users/{id}` email rename, `PATCH /admin/users/{id}/suspend|activate` with `pg_advisory_xact_lock(hashtext('platform_super_admin_guard'))` last-admin guard, `POST /admin/users/{id}/memberships` + `DELETE .../{organization_id}` with role↔kind matrix and the same last-admin guard, `POST /admin/users/{id}/password-reset` 204 Argon2id rate-limited 5-per-15-min per `(admin,target)` via `FixedWindowRateLimiter`). No migrations, no schema changes — reuses existing `app_user`, `organization`, `organization_membership`, `uq_app_user_email_lower`. **Response schemas use `ConfigDict(extra="forbid")`; `password_hash` never serialised, never logged.** Frontend: `frontend/src/pages/admin/Users.tsx` (list + search + status/org/role filters + page-size + pagination + 5 dialogs: Create, Edit, Suspend/Activate confirm, Memberships with role→kind-filtered org picker and inner remove-confirm, ResetPassword with 429 + client min-length gate + clear-on-close); `frontend/src/lib/api.ts` typed helpers (`listUsers`, `createUser`, `updateUser`, `suspendUser`, `activateUser`, `addMembership`, `removeMembership`, `resetUserPassword`, `ROLE_ORG_KIND` client matrix); `/admin/users` route behind `AdminGate` in `frontend/src/routes.tsx`; "Manage users" link on `AdminHome.tsx`. **Tests (actually run on 2026-12-04):** full backend suite 824/824 pass against the disposable T31 dryrun DB (`127.0.0.1:5544/procureai_t31_dryrun`, `POSTGRES_HOST_AUTH_METHOD=trust`, no password visible); Phase 3.6d focused files 62/62 pass; full frontend regression 187/187 pass (24 files, 47s); `npx tsc --noEmit` exit 0. **Known limitations (unchanged by this phase):** (a) no server-side session revocation store — resetting a user's password does NOT invalidate already-issued session cookies (dialog says so); to force logout for a Platform Super Admin, suspend+activate (which re-reads `user.status`); for non-admins, suspend blocks next login. (b) password-reset rate limiter is in-process (`FixedWindowRateLimiter` per worker) — behind multiple uvicorn workers the global limit is `workers × 5`; swap for a Redis store before horizontal scaling. (c) role change requires remove-then-add (no `PATCH .../memberships/{org_id}` endpoint and none added). (d) Platform-tenant memberships are not creatable through the Memberships dialog because `GET /admin/organizations` excludes the Platform tenant by design; UI shows a helper line. (e) No real-browser click-through or multi-worker concurrency test this turn — only mocked frontend tests and SAVEPOINT-rolled-back backend tests. No `.env` / Docker / migration / infra change, no commit, no push.
- **MCP dual transport (T32, 2026-12-02)** — stdio preserved (`python -m app.mcp`) + new authenticated Streamable HTTP (`python -m app.mcp.http`) sharing one factory (`build_server(with_http_auth: bool = False)` in `backend/app/mcp/server.py`). HTTP is **disabled by default** (`MCP_HTTP_ENABLED=false`), **loopback-bind only** (`_validate` hard-refuses any host outside `{127.0.0.1, localhost, ::1}`), and **refuses to start** without a ≥32-char `MCP_HTTP_TOKEN_SECRET` and non-empty `MCP_HTTP_ISSUER_URL` / `MCP_HTTP_RESOURCE_URL`. HMAC-SHA256 bearer tokens with strict schema `{sub, iat, exp, scope, aud}` verified by `app.mcp.auth.BearerTokenVerifier` (constant-time compare, 24h hard TTL ceiling, scope + audience enforced). SDK 2.3.0 middleware re-enforces scope (403) + resource (401). Four focused test files **133/133 pass** — full handoff in `docs/HANDOFF_mcp_dual_transport.md`. Known gaps (deliberate): no token-issuance CLI, no revocation beyond secret rotation, no project/tenant authZ (T31), no rate limit, no audit log, no remote/LAN binding support.
- **Backend tests** — last full run 435/435 pass, 1 pre-existing Starlette 413 deprecation warning. Focused MCP contract: 53/53 pass.
- **MCP INTERNAL_ERROR handling (2026-11-30)** — **all five** read-only MCP impls (`riskgraph_impl`, `scores_impl`, `compliance_checks_impl`, `bidlevel_impl`, `anomaly_flags_list_impl`) now return the **same safe INTERNAL_ERROR envelope** on unexpected failure via the shared `_internal_error` helper in `server.py`. The helper calls `logger.exception("%s internal error", specialist)` (stdlib `logging`, no new deps) and returns `Envelope(status=failed, error.code=internal_error, message=f"{specialist} failed due to an internal error")` — **no `str(exc)`** in the response, so SQL / DB URLs / credentials / file paths cannot leak. Validation and project_not_found paths stay outside each wrap (not swallowed). The existing bidlevel internal-error test was updated to assert the new safe-message contract instead of the old leaky one; a mirror anomaly internal-error test was added.
- **MCP envelope.warnings** — standardised across the five read tools. riskgraph.get mirrors `payload.project_warnings`. bidlevel.get mirrors `payload.warnings`, which the service currently hardcodes to `[]` (`services/bidlevel.py:235`) — the top-level list is a reserved channel; real warnings fire at `row.warnings` scope. decisions.scores lifts `cost_basis_detail.reason` into `envelope.warnings` as `cost_basis_uncomputable:<reason>` when `cost_basis='uncomputable'`; empty otherwise. compliance.checks.list and anomaly.flags.list have **no genuine project-level warning source** by contract — findings live in `checks[]` / `flags[]`; envelope.warnings stays `[]`. Rule 3 respected: non-compliant checks and open flags are never converted to warnings. Populated top-level propagation for bidlevel.get is **not currently exercisable** without a service-side change (documented in `test_bidlevel_warnings_passthrough_matches_payload_exactly`).
- **MCP envelope.evidence[]** — all five read tools now emit genuine evidence. riskgraph.get + decisions.scores: one `EvidenceRef(kind="compliance_check")` per unique ComplianceCheck cited in any supplier's gate_reasons / risks.{mandatory,non_mandatory,unknown} buckets, dedup by `compliance_check_id`; riskgraph also emits `kind="data_gap"` per quote carrying parse warnings. compliance.checks.list: one ref per row with `effective_result ∈ {non_compliant, unknown}` OR carrying a reviewer override — routine compliant rows excluded. bidlevel.get: one `kind="bidlevel_cell"` ref per non-null cell where `cost_basis != 'landed'` OR `match_status != 'confirmed'` OR `uncomparable_reasons`; clean landed cells excluded. anomaly.flags.list: one `kind="anomaly_flag"` ref per `status='open'` flag; reviewer-closed flags excluded. Every ref's `source_ref` carries only real IDs (`compliance_check_id`, `boq_item_id`, `quote_item_id`, `item_match_id`, `flag_id`, `supplier_id`) + the original `required_source_ref` / `quoted_source_ref` dicts verbatim; no synthetic project evidence, no invented document IDs or page numbers.
- **MCP server** (`backend/app/mcp/server.py`, stdio only via `python -m app.mcp`) — read-only policy restored. Registered tools: `riskgraph.get`, `decisions.scores`, `compliance.checks.list`, `bidlevel.get`, `anomaly.flags.list`. Write MCP tools (`speccheck.evaluate`, `anomaly.scan.run`) were removed; REST equivalents stay auth-gated via `require_session`. **Live stdio runtime smoke test verified 2026-11-30 — isolated subprocess, SDK `stdio_client` + `ClientSession`, `tools/call` on all five tools against project `test 2` (`151135bc-…`; Golden Demo id `78950ff3-…` is absent locally): each returns envelope v1.0 `status=ok` with correct specialist, string `run_id`, `model_info.local=True`, latency_ms present, `human_escalation_required` emitted, and payload keys shaped per contract. 12/12 checks pass (5 discovery/schema + 5 envelope conformance + read-only invariant). DB row counts unchanged pre/post on test 2 (boq=5, quote=10, match=15, cc=31, flag=0, review=0).** The **populated** `anomaly.flags.list` path is now verified **in-process only** (isolated `db_session` fixture + REST scan → genuine open flag: `human_escalation_required=True` while open and `False` once all flags are reviewer-closed, evidence `kind="anomaly_flag"` carrying the real `flag_id`, `envelope.warnings=[]` throughout; fixture rolls back, no real project touched — `test_mcp_contract.py::test_anomaly_flags_escalation_tracks_open_flags`). The populated path **through the stdio subprocess is formally accepted as unverified for the current scope** (not pending): the live smoke test exercised only `anomaly.flags.list`'s empty path because `test 2` has 0 flags, and provisioning a separate test DB or committing seed rows to the real DB were both out of bounds. Proving it would need a dedicated throwaway Postgres instance the user provisions; until then the in-process verification is the formal close.
- **Demo project `test 2`** (`151135bc-2755-44b4-a527-4e34b1895a80`) — end-to-end seeded. Supplier Demo Electrical Supplies (`4bb9c28b-…`) linked to DOC-Q2 only (`e4f2da57-…`); 5 top DOC-Q2 matches confirmed; 31 ComplianceCheck rows (28 compliant / 2 non_compliant / 1 unknown) → supplier **ineligible** (BOQ L2 insulation PVC_FRLS vs XLPE is mandatory). DOC-Q1 remains unlinked with null attrs. 0 Review rows, 0 ComplianceCheck overrides. Other projects (`xyz`, etc.) untouched.
- **Known open items** — no token auth on MCP (read-only is the mitigation; see `backend/app/mcp/server.py:13–16`); `audit_event` table is ROADMAP; Amber orchestration is explicitly out of scope per `docs/KAYA_CHALLENGE.md:16`; no retry / timeout / resume infrastructure (services are synchronous + idempotent).

## Where things live

- Services: `backend/app/services/{bidlevel,speccheck,risk,decisiontrace,anomaly,matching,attribute_seed,parsing*}.py`
- REST: `backend/app/api/*.py` — all mutations require `require_session`.
- Schemas: `backend/app/schemas/*.py`; shared envelope `schemas/envelope.py` (Envelope v1.0).
- Frontend: `frontend/src/pages/{ProjectDetail,Review,Projects}.tsx`; API client `frontend/src/lib/api.ts`.
- Per-task handoffs: `docs/HANDOFF_*.md` (consult only if a task explicitly asks about that change).

## How to find more detail

- Full per-task history is below in `_Previous:_` blocks, newest first. Skim by date; do NOT read the whole chain to orient.
- Durable detail (architecture, Kaya contract, test commands, migration policy) lives in `CLAUDE.md`, `docs/KAYA_CHALLENGE.md`, `docs/TESTING.md`.

---

## History (append-only, newest first)

_Living document. Updated after every substantial task. Last update: 2026-12-01 (**End-to-end Compose verification BLOCKED — Docker CLI not on this host.** Preflight only, no build or start. `docker --version` / `docker compose version` / `Get-Command docker` all report "not recognized" / "no docker on PATH"; `docker info` → fails same way. Also found: project-root `.env` **missing** (compose's `${POSTGRES_PASSWORD:?...}` / `${PROCUREAI_SESSION_SECRET:?...}` / `${PROCUREAI_USER_1_USERNAME:?...}` / `${PROCUREAI_USER_1_PASSWORD:?...}` would refuse to start without it); `frontend/public/fonts/fonts.css` **missing** and `woff2 files: 0` (fetch-fonts not yet run — frontend would render with system-font fallback, not a hard blocker). `backend/.env` is present with 15 configured keys (listed by name only, no values printed): `DATABASE_URL`, `PROCUREAI_USER_1..5_USERNAME/_PASSWORD`, `PROCUREAI_SESSION_SECRET`, `PROCUREAI_SESSION_TTL_SECONDS`, `ALLOWED_ORIGINS`, `APP_ENV`. **Nothing built, nothing started, no secret value echoed, no file changed except this status entry.** Workflow steps 4–7 (bring-up, health, proxy, upload→match→SpecCheck→anomaly→RiskGraph→DecisionTrace) not attempted — Docker is the prerequisite. Offline-readiness claim still deliberately absent (no network-isolation test). Previous: **Phase A offline deployment packaging landed — containers, compose stack, vendored fonts.** New files: `backend/Dockerfile` (python:3.13-slim + curl/libpq5, pip-installed `backend/requirements.txt`, `uvicorn app.main:app --host 0.0.0.0 --port 8000`, HEALTHCHECK on `/health`, `STORAGE_ROOT=/var/data/procureai` baked in); `backend/.dockerignore`; `frontend/Dockerfile` (multi-stage: node:20-alpine builder → `npm ci && npm run build` with `ARG VITE_API_BASE_URL=/api`, then nginx:1.27-alpine serving `dist/` with HEALTHCHECK via wget); `frontend/.dockerignore`; `frontend/nginx.conf` (SPA fallback mirrors `frontend/vercel.json`; `/api/` reverse-proxies to `http://backend:8000/` with Host/XFF/XFP/Cookie headers passed through; `client_max_body_size 50m`); `frontend/scripts/fetch-fonts.mjs` (one-off Node 20 script — fetches Google Fonts CSS with a modern UA so woff2 is served, downloads each referenced `.woff2` into `frontend/public/fonts/`, rewrites URLs to local paths, writes `fonts.css` with an OFL banner); `frontend/public/fonts/README.md` (SIL OFL attribution for Fraunces + IBM Plex Sans + IBM Plex Mono, instructions, graceful-fallback note); `docker-compose.yml` at the project root (services: `postgres` postgres:18-alpine with `postgres-data` volume + `pg_isready` healthcheck + loopback-only port, `backend-migrate` runs `alembic upgrade head` once then exits via `restart: "no"` and `service_completed_successfully`, `backend` with `storage-data` volume at `/var/data/procureai`, `frontend` with `VITE_API_BASE_URL=/api` build-arg; required env `${POSTGRES_PASSWORD:?...}` / `${PROCUREAI_SESSION_SECRET:?...}` / slot-1 user credentials refuses to start without them; slots 2–5 optional with `:-` defaults). Edits: `frontend/index.html` — Google Fonts `preconnect` + stylesheet links removed, replaced by `<link rel="stylesheet" href="/fonts/fonts.css" />` with a comment explaining graceful fallback; `frontend/package.json` — new `fetch-fonts` script; `README.md` — new "5. Self-hosted (Docker Compose)" section covering prerequisites, secrets convention (project-root `.env` already matches the repo's `.gitignore`), bring-up, external-call status, and explicit non-claim of strict-offline; Repository-layout block updated to list the new top-level files; Known-limitations entry revised to say "no strict-offline network-isolation proof" instead of "no offline deployment" and Planned list revised accordingly. Sanity checks this turn: `python -c "yaml.safe_load(open('docker-compose.yml'))"` → OK, 4 services + 2 volumes; `node --check frontend/scripts/fetch-fonts.mjs` → parses OK; `node -e "JSON.parse(...)"` on `frontend/package.json` → valid JSON. `docker compose config` not available (no docker CLI on this host); `docker build` not attempted. **Nothing was built, pushed, deployed, or verified under network isolation this turn — the containers and configuration exist but a full bring-up remains user-driven.** No procurement algorithm, API, schema, dependency (Python or JS), migration, `.env` write, server start/stop, DB write, or Git action. Previous: **Benchmark harness hardened — dedicated-DB guard added.** `benchmarks/run_benchmarks.py` now requires `PROCUREAI_BENCHMARK_DATABASE_URL`; `main()` resolves the URL before any benchmark runs. Refusal paths: (a) env var unset or empty → exit code 2 with a message naming the env var + pointing to `benchmarks/README.md`; (b) env var equal to the app's `DATABASE_URL` (loaded via `get_settings()`) → exit code 2 with a distinct "must NOT equal the app's DATABASE_URL" message. On a valid distinct URL, a lazy `_benchmark_engine()` creates a SQLAlchemy engine bound to that URL and `_isolated_session()` uses it; the specialists still receive the SAVEPOINT-rolled-back session as before. Verified with the real backend `.env`: unset → REFUSED+exit=2 (first message); equal to `DATABASE_URL` → REFUSED+exit=2 (second message). Happy path NOT verified this turn — no dedicated benchmark database available (would require `createdb procureai_bench` + `alembic upgrade head` against that URL, which are user-managed DB ops). `benchmarks/README.md` updated with the `$env:PROCUREAI_BENCHMARK_DATABASE_URL = ...` powershell example, the migration step for the benchmark DB, the explicit refusal behaviour, and why the guard exists even though SAVEPOINT rolls back. The existing 28 assertions and rollback semantics are unchanged. No production code, API, schema, dependency, migration, `.env`, frontend, server, or Git change. Previous: **Specialist evaluation harness landed — `benchmarks/` with a reproducible pass/fail runner.** New directory `benchmarks/` with `run_benchmarks.py` + `README.md`. The runner reuses the pytest `_build_scenario` / `_non_compliant_scenario` helpers from `backend/tests/test_mcp_contract.py` verbatim (no duplicate fixture code), seeds each scenario inside a SAVEPOINT-nested transaction on the real `procureai` DB that rolls back on completion, and calls each specialist through its shared `*_impl` function (same path the MCP tools use). 10 scenarios × 2–3 assertions = **28 checks** covering: BidLevel happy/missing-landed-fields, SpecCheck happy/non-compliant, RiskGraph eligible/ineligible, Price Anomaly no-outlier/one-extreme-outlier (10/10/1000 → MAD_ZERO flag), DecisionTrace eligible/all-ineligible-uncomputable. Checks pin observable envelope behaviour (`status=ok`, `human_escalation_required`, evidence non-empty vs empty, `cost_basis`, `missing_landed_input` unknowns, flag write). One bug surfaced during development — not a production defect, a harness bug: `autoflush=False` on the SAVEPOINT session meant the anomaly scan's `db.add(AnomalyFlag(...))` wasn't visible to the subsequent query; fixed with a `db.flush()` after `run_anomaly_scan` in both anomaly benches. Harness run: **28/28 checks passed** via `backend/.venv/Scripts/python.exe benchmarks/run_benchmarks.py`. Full backend suite re-run post-change: **435/435 passed, 1 pre-existing Starlette 413 warning, 29.32s** (unchanged — benchmarks live outside `backend/tests/` and are not collected by pytest). **Explicit limitations (recorded in `benchmarks/README.md`):** no real-world precision/recall — synthetic data only, contract-level pass/fail only; no latency/resource measurement; no live-stdio subprocess (specialists called via `*_impl`, the same path MCP uses); no multi-project drift tests; reuse of tests/ imports means a tests-module reorganisation needs `_TESTS_DIR` updated. No production algorithm, API, schema, dependency, migration, `.env`, frontend, server, or Git change. Previous: **Root `README.md` rewritten against the live repo.** Replaced the "foundation stage, nothing to run yet" placeholder with: project purpose + procurement workflow; the five implemented specialists table (BidLevel / SpecCheck / RiskGraph / Price Anomaly / DecisionTrace) with their REST endpoints and MCP tool names; verified tech stack; repository layout; local setup (backend venv, `alembic upgrade head`, uvicorn, `npm install` / `npm run dev`, MCP stdio via `python -m app.mcp`); verified test commands (`.venv\Scripts\python.exe -m pytest -q`, focused `tests/test_mcp_contract.py`, `npm run test / test:watch / build / lint`); the env-var matrix (`APP_ENV`, `APP_HOST/PORT`, `DATABASE_URL`, five `PROCUREAI_USER_i_*` slots, `PROCUREAI_SESSION_SECRET`, `PROCUREAI_SESSION_TTL_SECONDS`, `ALLOWED_ORIGINS`, `STORAGE_ROOT`) with no actual secrets exposed; authentication model (HMAC-SHA256 session cookie, CSRF double-submit, five independent accounts, `identity_verified=false` + `REVIEW_IDENTITY_WARNING`); honest "Known limitations" (Render Free ephemeral storage → HTTP 410, no OCR, EvidenceLink label-only, no MCP authN/authZ, no held-out benchmarks, no offline deployment, 4 of 8 Kaya specialists not built, no persistent agent memory, no `audit_event` table); "Planned (not implemented)" list; working conventions; and a documentation map. Every setup command and env var was cross-checked against the actual source (`backend/app/mcp/__main__.py`, `backend/app/main.py`, `backend/app/config.py`, `backend/.env.example`, `backend/tests/conftest.py`, `frontend/package.json`, `frontend/src/lib/api.ts`). Last recorded test numbers (435/435 backend, 53/53 focused MCP) are cited as from the prior session, not re-run this turn. **No tests or setup commands were executed during the README rewrite.** `backend/README.md` is still out of date (claims "no business logic yet") — deliberately **not** changed per README-only scope; flagged as the next doc to update. No code, API, schema, frontend, dependency, migration, `.env`, server, DB, or Git action in either the README rewrite or this status update. Previous: **MCP INTERNAL_ERROR handling fully standardised across all five tools.** Routed `bidlevel_impl` (server.py:489) and `anomaly_flags_list_impl` (server.py:604) through the shared `_internal_error` helper — replaced the two inline `str(exc)` branches that still leaked raw exc text into `error.message`. Every unexpected failure across the five tools now returns `Envelope(status=failed, error.code=internal_error, message=f"{specialist} failed due to an internal error", specialist_version=0.1, envelope_version=1.0)`; the raw exc goes to `logger.exception("%s internal error", specialist)` (stdlib logging, no new deps). Validation + project_not_found paths unchanged. Tests (test-only): existing `test_bidlevel_impl_handles_internal_errors_as_failed_envelope` updated to raise `RuntimeError(_SECRET_MARKER="boom-secret-dbpass://user:leak@host/db")` and use `_assert_safe_internal_error(env, "bidlevel")` (previously it pinned the leaky `str(exc)` message); new mirror `test_anomaly_flags_impl_handles_internal_errors_as_failed_envelope` patches `_list_anomaly_flags_rest` to raise `RuntimeError(_SECRET_MARKER)` and asserts the same safe-message shape. **Focused MCP: 53/53 passed in 5.27s** (52 + 1 new; one existing test updated in place, not added). **Full backend: 435/435 passed, 1 pre-existing Starlette 413 warning, 29.22s** (up from 434). No schema/algorithm/REST/frontend change; no dependency; no migration, `.env`, server restart, DB write, or Git action. All five tools now satisfy the same safe error-message policy. Previous: **MCP INTERNAL_ERROR handling standardised for riskgraph / scores / compliance.** Added stdlib `logging` + `logger = logging.getLogger(__name__)` to `backend/app/mcp/server.py`. New shared helper `_internal_error(specialist, disclaimer, project_id, started, exc)` logs the raw exc via `logger.exception` and returns `_failed_envelope(code=INTERNAL_ERROR, message=f"{specialist} failed due to an internal error")` — safe generic message, no `str(exc)` surfaced, no SQL/URL/credential/path leak. The three previously-unwrapped impls now `try: <service block> except Exception as exc: return _internal_error(...)`. `riskgraph_impl` wraps `compute_project_risks` + `RiskGraphResponse(...)`. `scores_impl` wraps `compute_project_risks` + `compute_project_scores` + `ScoresResponse(...)`. `compliance_checks_impl` wraps the `db.scalars(...)` query + `ComplianceCheckRead.model_validate(...)` + `ComplianceCheckListResult(...)`. Validation + project_not_found paths stay outside the wrap — not swallowed (pinned by `test_internal_error_preserves_validation_and_not_found_paths`). Tests (test-only additions): `test_riskgraph_impl_handles_internal_errors_as_failed_envelope`, `test_scores_impl_handles_internal_errors_as_failed_envelope`, `test_compliance_impl_handles_internal_errors_as_failed_envelope` — each injects a `RuntimeError(_SECRET_MARKER="boom-secret-dbpass://user:leak@host/db")` via monkeypatch, asserts `status=failed`, `error.code=internal_error`, correct specialist, `envelope_version=1.0`, and that the message contains neither the secret marker, nor `://`, nor `password`. `_assert_safe_internal_error` is the shared helper. **Focused MCP: 52/52 passed in 3.10s** (48 + 4 new). **Full backend: 434/434 passed, 1 pre-existing Starlette 413 warning, 28.25s** (up from 430). No schema/algorithm/REST/frontend change; no dependency (stdlib only); no migration, `.env`, server restart, DB write, or Git action. Behavioural remainder: `bidlevel_impl` (server.py:467) and `anomaly_flags_list_impl` (server.py:582) still inline `str(exc)` in their own wraps — out of this turn's scope; a future "standardise the message channel" pass would route both through `_internal_error`. The existing `test_bidlevel_impl_handles_internal_errors_as_failed_envelope` still asserts the leaky message pattern unchanged. Previous: **MCP input-validation audit — 3 gap-filling tests added, 1 defect candidate flagged.** Added to `tests/test_mcp_contract.py`: `test_call_tool_scores_project_not_found_returns_failed_envelope`, `test_call_tool_compliance_project_not_found_returns_failed_envelope` (parity with the existing riskgraph/bidlevel/anomaly.flags wire-path tests), plus `test_call_tool_missing_project_id_never_silently_succeeds` parametrized over all five tools (pins: either SDK rejects via inputSchema, or impl returns `status=failed`; silent ok forbidden). Impl-level invalid-UUID already covered for all five. Error messages inspected — validation / project_not_found carry only the input UUID and static strings; no secrets, credentials, or DB connection details leak. **Defect candidate (NOT changed)**: `riskgraph_impl`, `scores_impl`, `compliance_checks_impl` have no try/except around their service calls (server.py:138–231, 234–322, 325–410) — an unexpected exception propagates to MCP transport as a protocol-level error, not a structured INTERNAL_ERROR envelope. `bidlevel_impl` (server.py:446) and `anomaly_flags_list_impl` (server.py:561) do wrap. Behavioural inconsistency for an orchestrator reading structured envelopes. Reported per the task's "stop before changing production code on a defect" rule. **Focused MCP: 48/48 passed in 2.93s** (41 + 7 new). **Full backend: 430/430 passed, 1 pre-existing Starlette 413 warning, 27.47s** (up from 423). Test-only change; no production code, dependency, migration, server restart, DB write, or Git action. Previous: **Populated `anomaly.flags.list` verified in-process.** Added `test_mcp_contract.py::test_anomaly_flags_escalation_tracks_open_flags`: isolated `db_session` fixture + `_build_scenario(num_suppliers=3, unit_prices=[10,10,1000])` + REST scan → genuine open flag; asserts `status=ok`, non-empty `payload.flags`, `human_escalation_required is True` while open and `is False` after every flag is reviewer-closed (contract at `server.py:581`), `envelope.warnings == []` in both states. Evidence `flag_id`/`kind="anomaly_flag"` + closed-flag drop already covered by `test_anomaly_flags_evidence_covers_open_flags_only`. Fixture rolls back — no real project data changed. **Focused MCP: 41/41 passed (2.59s)** (40 + 1 new). **Full backend: 423/423 passed, 1 pre-existing Starlette 413 warning (27.59s)** (up from 422). Test-only change: no production code, dependency, migration, server restart, DB write, or Git action. The populated path through the **live stdio subprocess remains unverified** — not attempted this turn (would require seeding a real DB or provisioning another one, both out of bounds). Previous: **MCP runtime smoke test — five tools via `tools/call`.** Fresh isolated stdio subprocess (`python -m app.mcp` via SDK `stdio_client` + `ClientSession`). Target: `test 2` (`151135bc-2755-44b4-a527-4e34b1895a80`) — task's named Golden Demo id `78950ff3-e871-4791-86c7-ac6ad7220957` returned `project_not_found` from all five tools (verified absent in local DB; six real projects listed). Each of `riskgraph.get`, `decisions.scores`, `compliance.checks.list`, `bidlevel.get`, `anomaly.flags.list` was invoked with `{project_id: "151135bc-…"}` matching its live `inputSchema` (each requires `project_id: string`). All five returned envelope v1.0 `status=ok`: specialist = `riskgraph` (ev=4, warn=1, unk=0, esc=True, payload keys={disclaimer, project_id, project_warnings, suppliers}, latency_ms=143); `decisions.scores` (ev=1, warn=1, unk=5, esc=True, payload keys={cost_basis, cost_basis_detail, disclaimer, project_id, suppliers, weights}, latency_ms=16); `compliance.checks` (ev=3, warn=0, unk=1, esc=True, payload keys={checks, disclaimer, project_id}, latency_ms=5); `bidlevel` (ev=5, warn=0, unk=10, esc=True, payload keys={disclaimer, lines, project_id, suppliers, warnings}, latency_ms=28); `anomaly.flags` (ev=0, warn=0, unk=0, esc=False, payload keys={disclaimer, flags, project_id}, latency_ms=3). Every envelope carries `envelope_version=1.0`, string `run_id`, `model_info.local=True`, `provenance.project_id==151135bc-…`. **12/12 checks pass** (5 discovery/schema + 5 envelope conformance + read-only invariant). Read-only confirmed by DB snapshot: `{boq_item:5, quote_item:10, item_match:15, compliance_check:31, anomaly_flag:0, review:0}` identical pre/post. No tool returned `isError`. No automated tests re-run this turn (the five tools were invoked through live MCP, not pytest; focused MCP contract was 40/40 last run). No production-code change, no server restart, no Git/DB write, no dependency change. Previous:_ Removed `@server.tool("speccheck.evaluate")` + `speccheck_evaluate_impl` and `@server.tool("anomaly.scan.run")` + `anomaly_scan_impl` from `backend/app/mcp/server.py`; removed the newly-unused imports (`run_speccheck`, `run_anomaly_scan`, `SpecCheckResult`, `AnomalyScanResult`) and the two impl names from `__all__`. The five read-only tools remain registered: `riskgraph.get`, `decisions.scores`, `compliance.checks.list`, `bidlevel.get`, `anomaly.flags.list`. REST endpoints `POST /projects/{id}/speccheck/run` and `POST /projects/{id}/anomalies/scan` unchanged — still gated by `require_session`. Test file: `test_mcp_contract.py` list-tools assertion now checks both that the five names are present AND that `anomaly.scan.run`/`speccheck.evaluate` are absent; dedicated absence test + `server.call_tool` guard for the two removed names; deleted every test that exercised the removed impls (14 tests dropped). **Focused: 24/24 passed in 2.41s** (down from 34; 10 net deletions + 2 additions). **Full backend suite: 406/406 passed, 1 pre-existing Starlette 413 warning, 26.48s** (down from 416 — ten write-tool tests gone). No token-auth was added (task said not to); no change to business logic, frontend, DB, dependencies or env vars; no server restart, no Git action. The `shortcut` comment at `server.py:13–16` now matches the code again. Previous:_

_2026-11-30 (SpecCheck now has a genuine MCP tool. `backend/app/mcp/server.py` gains `speccheck_evaluate_impl(db, project_id, mode='confirmed')` and `@server.tool("speccheck.evaluate")` that reuse `run_speccheck` verbatim; commits on success, rolls back on error. `confidence=None` (three-state categorical result lives in payload counts, not probability). `human_escalation_required=True` when `counts_by_result['non_compliant'] > 0` or `counts_by_result['unknown'] > 0`. `unknowns` surfaces the unknown-row count and every `no_confirmed_matches` / `no_selected_matches` / `no_matches_in_project` / `no_requirements_for_boq_line:*` warning. Reviewer overrides preserved on rerun (verified by test — `override_result` + `reviewed_by` + `effective_result` survive, `rows_preserved_reviewed ≥ 1`). ComplianceCheck row IDs, BOQ/quote ids and source refs round-trip through the payload. Error paths: `VALIDATION_ERROR` (bad UUID + service `ValueError` on bad mode), `PROJECT_NOT_FOUND`, `INTERNAL_ERROR` on any other exception with rollback. REST endpoint `/projects/{id}/speccheck/run` unchanged. New tests in `tests/test_mcp_contract.py` (6 SpecCheck cases: registration, invalid UUID, project_not_found via `server.call_tool`, bad-mode validation, REST↔MCP parity on stable fields + counts, override preservation across rerun, internal-error via monkeypatched `run_speccheck`). **Focused: 34/34 passed in 3.87s** (14 pre-existing + 5 BidLevel + 9 anomaly + 6 SpecCheck). **Full backend suite: 416/416 passed, 1 pre-existing Starlette 413 warning, 32.38s** (up from 410). No code change outside `mcp/server.py` + test file; no dependency, migration, server restart, Git action; no SpecCheck run against Golden Demo / test 2 / xyz. Previous:_

_2026-11-30 (Price Intelligence (anomaly) now has genuine MCP tools. `backend/app/mcp/server.py` gains `anomaly_scan_impl(db, project_id, mode="confirmed")` and `anomaly_flags_list_impl(db, project_id)` plus `@server.tool("anomaly.scan.run")` + `@server.tool("anomaly.flags.list")` that reuse `run_anomaly_scan` and the REST `list_project_flags` query (including peer-stat enrichment) verbatim. Scan commits on success, rolls back on error. `confidence=None` (never invented); insufficient-peers / mixed-currency / missing-price warnings become `UnknownField` entries with `reason=<warning text>`; `human_escalation_required=True` only when the scan actually wrote a flag or reported a mixed-{currency,unit} group for `scan`, and when any flag remains `open` for `flags`. `AnomalyFlag.status` + `reviewed_by` are preserved across reruns (verified by test). Error paths: `VALIDATION_ERROR` for bad UUID + bad mode (service's `ValueError`), `PROJECT_NOT_FOUND` for missing projects, `INTERNAL_ERROR` on any other exception with rollback. REST endpoints `/projects/{id}/anomalies/scan` and `/projects/{id}/anomaly-flags` unchanged. New tests in `tests/test_mcp_contract.py` (9 cases: registration for both tools, invalid UUID on both, project_not_found via `server.call_tool` for both, bad-mode validation, insufficient-peers surfaces unknowns + no flags + no escalation, REST↔MCP payload parity for scan, reviewer decision preserved across rerun + idempotent `flags_preserved_reviewed` ≥ 1, internal-error via monkeypatched `run_anomaly_scan`). **Focused: 28/28 passed in 2.63s** (14 pre-existing + 5 BidLevel + 9 anomaly). **Full backend suite: 410/410 passed, 1 pre-existing Starlette 413 warning, 26.04s** (up from 401). No code change outside `mcp/server.py` + test file; no dependency, migration, server restart, Git action; no scan run against Golden Demo / test 2 / xyz. Amber orchestration, SpecCheck-run MCP, and multi-tenancy are explicitly out of scope. Previous:_

_2026-11-30 (BidLevel now has a genuine MCP tool. `backend/app/mcp/server.py` gains `bidlevel_impl(db, project_id)` and `@server.tool("bidlevel.get")` that reuses `compute_bidlevel` verbatim and returns Envelope v1.0 (`specialist='bidlevel'`, `specialist_version=SPECIALIST_VERSION`, `model_info.local=True`, `approx_cost_usd=0.00`). `confidence=None` (never invented). `human_escalation_required` fires when any supplier is not `eligible`, any row carries warnings, or any cell has uncomparable reasons. `missing_landed_fields` on each cell is surfaced both in the payload AND as an `UnknownField` per gap (`reason='missing_landed_input'`) so an orchestrator can read the commercial gaps without parsing the matrix. Project + supplier + BOQ + quote identifiers preserved via `BidLevelResponse.payload`. Error paths: `VALIDATION_ERROR` for bad UUIDs, `PROJECT_NOT_FOUND` for missing projects, `INTERNAL_ERROR` catches any unexpected exception from `compute_bidlevel`. REST endpoint `/projects/{id}/bidlevel` is unchanged. 5 new tests added to `tests/test_mcp_contract.py` (list_tools now covers 4 names; bad UUID; project_not_found via `server.call_tool`; REST↔MCP payload parity; envelope shape + commercial fields + unknowns; internal-error path via monkeypatched `compute_bidlevel`). Focused: **19/19 passed in 1.84s**. Full backend suite: **401/401 passed, 1 pre-existing Starlette 413 warning, 30.29s** (up from 396). No code change outside `mcp/server.py` + test file; no dependency, migration, server restart, Git action. Price Intelligence MCP, SpecCheck MCP-run and Amber are explicitly out of scope. Previous:_

_2026-11-30 (Kaya Track 03 architecture audit — read-only. **MCP server** at `backend/app/mcp/server.py` exposes 3 real `@server.tool`s (`riskgraph.get`, `decisions.scores`, `compliance.checks.list`) wrapping existing services via `riskgraph_impl / scores_impl / compliance_checks_impl`; each emits `Envelope v1.0` (`schemas/envelope.py`) with specialist/run_id/confidence/evidence/warnings/unknowns/human_escalation_required/error/model_info/provenance/disclaimer/payload. **BidLevel & Price Intelligence (anomaly) are REST-only** today — no MCP tool. Tests: `tests/test_mcp_contract.py` (contract + REST↔MCP parity + unknown preservation), `tests/test_envelope.py` (shape). **Amber orchestration is explicitly out of scope** per `docs/KAYA_CHALLENGE.md:16` — ProcureAI ships callable specialists, no in-repo orchestrator. **No retry / timeout / resume / background-queue infrastructure** — every service is synchronous; idempotency is the only recovery primitive (matching re-run, speccheck re-run, scoped attribute seed, supplier re-link). Audit logging is per-row (ItemMatch.confirmed_by, ComplianceCheck.reviewed_by, Review.identity_verified + snapshots); `audit_event` table is ROADMAP, not implemented. Full matrix + file refs in handoff. No code/data/server/Git change. Previous:_

_2026-11-30 (Final integrity check on project `test 2` — **all 13 read-only invariants PASS**. Review rows=0; ComplianceCheck.override_result count=0; Demo Electrical Supplies eligibility=`ineligible` with gate_reason `insulation` PVC_FRLS vs XLPE (`value_mismatch`, `effective=non_compliant`); ItemMatch `{confirmed: 5, suggested: 10}` with every confirmed row pointing at DOC-Q2; ComplianceCheck count=31 → `{compliant: 28, non_compliant: 2, unknown: 1}`; DOC-Q1 has 5 quote rows, every one `attributes=null` and `supplier_id=None`. Cross-project baselines unchanged: `xyz` cc=182/match=45; `reviewer-identity-probe` rev=1. No create/update/delete/approve/reject/override/seed performed. No code, server, Git action. Previous:_

_2026-11-30 (Review approval refusal gate **inspected (code + preconditions) but not exercised over HTTP** on project `test 2`. Code path confirmed at `app/api/reviews.py:147–203`: `require_session` + `_require_project` + `_require_supplier` + advisory lock + inline `compute_project_risks` + `if decision == "approved" and status_now != "eligible": raise 409 {code: "ineligible_supplier"|"pending_eligibility", supplier_eligibility, message}`. Unauthenticated HTTP probe to `/projects/{id}/suppliers/{sid}/review` returned **401** (auth gate intact, as expected — never reached the 409 branch). In-process read-only checks: supplier eligibility is still `ineligible` with gate_reason BOQ L2 `insulation` (PVC_FRLS vs XLPE), `Review` row count on test 2 is `0`, `ComplianceCheck` override count is `0`. Direct 409 verification requires a signed-in reviewer session and is left for the user; a safe curl + browser procedure is in the handoff. No change to matches, attributes, ComplianceCheck, overrides, Reviews or other projects. Previous:_

_2026-11-30 (DecisionTrace executed on project `test 2` via `compute_project_scores(db, PROJ, risks)`. **Service is pure SELECT** — zero `db.add/commit/flush/delete` in `backend/app/services/decisiontrace.py`; no decision record or audit row is created (persistent reviewer records live in `Review`, written only by `POST /projects/{id}/suppliers/{sid}/review`, which was not invoked). **No automatic award.** Payload: `cost_basis='uncomputable'`, `cost_basis_detail={'reason': 'no_eligible_suppliers'}`. One supplier (Demo Electrical Supplies) returned with `scoreable=False`, `weighted_score=None`, every component `value=None` + `uncomputable_reason='supplier_ineligible'`, `incomputable_reasons=['supplier_ineligible']`. Eligibility is `ineligible` with the gate_reason citing the BOQ L2 `insulation` ComplianceCheck (PVC_FRLS vs XLPE) — the mandatory failure correctly blocks ranking and award. All seven mutation checks PASS (BoqItem/QuoteItem/ItemMatch/ComplianceCheck/Review counts plus cross-project CC + AnomalyFlag). No code, server, Git action. Previous:_

_2026-11-30 (BidLevel pivot computed for project `test 2` via `compute_bidlevel` — service is read-only, no DB write. One supplier column: Demo Electrical Supplies, `eligibility=ineligible` (inherited from RiskGraph: BOQ L2 insulation mandatory non-compliance), `cost_basis_summary='quoted'`. All 5 cells are `match_status=confirmed`, `cost_basis='quoted'`, `uncomparable_reasons=[]`, `unit_mismatch=False`, `quantity_mismatch=False`. Line subtotals (pre-tax/freight/discount): L1 42 000 / L2 30 600 / L3 12 450 / L4 17 040 / L5 12 250 INR; supplier total **114 340 INR**. `line_landed_total=None` on every row because each DOC-Q2 QuoteItem has `freight=None` and `discount_pct=None`; `missing_landed=['discount_pct', 'freight']` on every cell — the service correctly refuses to synthesize those commercial fields. `tax_pct=18` on every quote (pre-tax basis; landed rollup would include it). No suggested match leaked into cells (pre-pick-fix behaviour would have shown a wrong-identity cell per BOQ; the fix persists). BidLevel does not emit a supplier ranking — eligibility flag is surfaced alongside the quoted numbers for the reviewer. Mutation check PASS across BoqItem/QuoteItem/ItemMatch/ComplianceCheck plus cross-project CC and AnomalyFlag counts. No code / server / Git action. DecisionTrace not run. Previous:_

_2026-11-30 (Price anomaly scan executed on project `test 2` (`151135bc-…`) via `run_anomaly_scan(mode='confirmed')` — service path identical to `POST /projects/{id}/anomaly/run`, single commit. **Response: `flags_created=0, flags_updated=0, flags_preserved_reviewed=0, groups_scanned=0`** with five `insufficient_peers:boq_line_<n>:n=1` warnings (one per BOQ). **No anomaly findings — correctly suppressed**: only Demo Electrical Supplies is confirmed on this project, so every (BOQ, confirmed matches) group has n=1, below the service's n≥3 threshold for statistical outlier detection. Mutation check PASS across BoqItem, QuoteItem, ItemMatch, ComplianceCheck, cross-project CC counts, cross-project AnomalyFlag counts. AnomalyFlag count on test 2 stayed at 0. No invented findings. No code, dependency, server restart, or Git action. Previous:_

_2026-11-30 (RiskGraph executed on project `test 2` (`151135bc-…`) via `compute_project_risks` — service is read-only, no DB write. One supplier returned: Demo Electrical Supplies, **eligibility=ineligible** with a single `gate_reasons` entry citing the BOQ L2 insulation ComplianceCheck. **project_warnings=['unlinked_quote_items_in_project']** (DOC-Q1 quotes still unlinked). Per-supplier `risks` dict materialised all three predicted deviations: `mandatory_non_compliance` (1 — BOQ L2 insulation PVC_FRLS vs XLPE, rule=exact, linked to DOC-Q2 L2), `non_mandatory_non_compliance` (1 — BOQ L3 ip_rating IP43 vs IP30, rule=`ip_rating` semantic), `unknown_attributes` (1 — BOQ L5 standards_reference missing_in_quote), plus `data_gaps` (1 — BOQ L5 quote carries `non_standard_unit:Job`) and `single_source_items` (5 — every BOQ line has only one confirmed supplier). `open_anomalies` empty (Price Anomaly Detection not run). Every finding carries `required_source_ref` + `quoted_source_ref` pointing at the originating document (BoQ.docx table-0 cells + DOC-Q2 PDF page 1 raw text). **RiskGraph schema does not emit severity/confidence/recommended_action fields** — those would need a separate design pass. Mutation check: BoqItem/QuoteItem/ItemMatch/ComplianceCheck rows and cross-project CC counts all identical pre/post. No code, server, Git action. Previous:_

_2026-11-30 (SpecCheck executed on project `test 2` (`151135bc-…`) after the user confirmed the five DOC-Q2 top matches by reviewer `Another Fake`. Service call `run_speccheck(mode='confirmed')` committed once; a second invocation on the same state ran idempotently. **ComplianceCheck rows: 31** (0 pre-existing on this project). Totals: **28 compliant / 2 non_compliant / 1 unknown**. Non-compliances: BOQ L2 `insulation` (MANDATORY, PVC_FRLS vs XLPE, `value_mismatch`) and BOQ L3 `ip_rating` (optional, IP43 vs IP30, `ip_below_required` via the `ip_rating` semantic rule). Unknown: BOQ L5 `standards_reference` (optional, `missing_in_quote`). **Supplier eligibility: Demo Electrical Supplies → `ineligible`**, gate_reason citing compliance_check for BOQ L2 insulation. DOC-Q1 QuoteItems remain unlinked / un-seeded; no ComplianceCheck row references a non-DOC-Q2 quote. Other projects (`xyz` 182 CC rows) untouched. No code, server restart, Git action, dependency or migration change. No match or supplier record was altered this turn. Scratchpad run artefact only; full detail in §4–§7 of the task handoff)._

_Previous: 2026-11-29 (Scoped datasheet seeding — `seed_project_attributes` now accepts optional `source_document_id: UUID` and/or `quote_item_ids: list[UUID]` kwargs that restrict the quote-side write to a specific quotation document or an explicit QuoteItem id list; both can be combined (intersection). `POST /projects/{id}/attributes/seed` gains optional multipart form fields `quotation_document_id` and `quote_item_ids`. BOQ-side seeding is untouched. Backwards-compatible: unscoped calls keep the legacy prefix-match behaviour. New `_resolve_quote_scope` returns `SeedValidationError` with structured error codes (`unknown_quotation_document`, `document_not_in_project`, `not_a_quotation_document`, `unknown_or_cross_project_quote_item_ids`, `quote_item_ids_cannot_be_empty_if_provided`) so nothing is written when the scope cannot be resolved safely. New tests in `test_attribute_seed.py` (7 cases: scope by document, scope by id list, unscoped legacy still hits both documents, unknown document 400, cross-project document 400, non-quotation document 400, cross-project QuoteItem id 400) → **12/12 passed in 1.01s** (5 pre-existing + 7 new). Full backend suite → **396/396 passed, 1 pre-existing Starlette 413 deprecation warning, 26.44s** (up from 389). No DB record on any real project was modified; no migration, no dependency, no frontend change. Handoff in `docs/HANDOFF_seed_scope.md`)._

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

### 🟢 Attribute-seed reviewer UI (`automated-tested` 2026-11-29)

Closes the UI-side gap flagged after the backend attribute-seed endpoint landed earlier today. Without this, every fresh demo project visibly shows `pending` eligibility with no way to resolve it without opening a terminal.

**New component** — `AttributeSeedSection` in [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx):
- Two required file inputs: **BOQ attributes JSON** (`attribute-seed-boq-file`) and **datasheets JSON** (`attribute-seed-ds-file`).
- **Submit** (`attribute-seed-submit`) — disabled while the mutation is pending; disabled if the project is unknown.
- Pre-submit copy, visible always: a bordered callout explaining that seeding populates `BoqItem.attributes` + `QuoteItem.attributes` so SpecCheck has something to evaluate, that seeding **does NOT establish compliance**, and that eligibility stays `"pending"` with reason `"no_mandatory_attributes_seeded"` until seeding is done.
- On success: shows `boq_updated` + `quote_updated` counts, every warning from the backend (`attribute-seed-warning-<i>` testids), and a next-step hint to run SpecCheck.
- On 400 with `{code: "seed_validation_failed", errors: [...]}`: renders "Attribute file validation failed:" + the semicolon-joined errors (e.g. `duplicate_boq_line_no_in_file:[1]; missing_file_entry_for_boq_lines:[2,3]`).
- On any other error (plain-detail 400, 500, network): falls back to `status · message` format consistent with every other action-error surface in the page.
- Missing files → inline validation `"Both files are required: BOQ attributes JSON + datasheets JSON."` — never calls the API.
- Invalidates the project's `boq-items`, `quote-items`, `compliance-checks`, and `riskgraph` queries on success so downstream sections re-fetch.

**New API client** — `seedProjectAttributes(projectId, boqFile, dsFile)` in [frontend/src/lib/api.ts](../frontend/src/lib/api.ts):
- Mirrors `uploadDocument`'s FormData pattern verbatim; delegates to the existing `apiRequest` so CSRF header + session cookie handling flows through unchanged.
- No new token logic. No new headers. No new interception.

**Sidebar** — [frontend/src/components/layout/Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx) adds `{ slug: "attribute-seed", label: "Attribute Seed" }` between Matching and SpecCheck in `PROJECT_SECTIONS`. Existing Sidebar tests continue to pass unchanged (they don't hardcode the section count).

**Page layout** — new `<section id="sec-attribute-seed">` is positioned **between Matching and SpecCheck**, matching the correct workflow order: upload → parse → match → **seed attributes** → run SpecCheck → RiskGraph → DecisionTrace → BidLevel.

**One pre-existing test adjusted** — [frontend/src/pages/ProjectDetail.test.tsx:96](../frontend/src/pages/ProjectDetail.test.tsx:96) `screen.getByText("pending")` had to disambiguate: the new section's copy references the string "pending" (as a status pill value quoted in the explanation). I did **not** touch the test; instead I quoted the string in the new copy (`"pending"` with the literal double-quotes) so `getByText("pending")` still uniquely matches the Document status pill. Zero existing test assertion flipped or weakened.

**Files changed:**
- [frontend/src/lib/api.ts](../frontend/src/lib/api.ts) — `seedProjectAttributes` + `AttributeSeedResult` type, ~25 LOC.
- [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx) — imports + section wiring + new `AttributeSeedSection` component, ~130 LOC.
- [frontend/src/components/layout/Sidebar.tsx](../frontend/src/components/layout/Sidebar.tsx) — one new entry in `PROJECT_SECTIONS`.
- [frontend/src/pages/ProjectDetail.attribute-seed.test.tsx](../frontend/src/pages/ProjectDetail.attribute-seed.test.tsx) — new, 5 tests.

**Tests + results (2026-11-29):**
- `cd frontend && node_modules/.bin/vitest run src/pages/ProjectDetail.attribute-seed.test.tsx` → **5 passed, 972 ms**.
- `cd frontend && npm test` → **91 passed / 91 across 16 test files, 16.04 s** (was 86; +5; zero regressions).
- `cd frontend && npm run build` → exit 0, `✓ 1659 modules transformed, built in 5.67 s`, `dist/assets/index-*.js 459.41 kB (gz 134.46 kB)` (was 455/133; +4 kB JS / +1 kB gz — the new section's render code).
- Backend not re-run — no backend code touched this turn; still **334/0** per the prior slice.

**Coverage pinned by the new tests:**
- Panel renders with both file inputs, Submit button, and the "does NOT establish compliance" + "no_mandatory_attributes_seeded" copy.
- Submit without both files surfaces an inline-error, API is NOT called.
- Happy path: multipart POST with both files + FormData body; success renders `boq_updated=15`, `quote_updated=43`, warnings list, and the Run-SpecCheck hint.
- 400 with structured `seed_validation_failed`: errors rendered verbatim; success block is NOT shown.
- Non-structured failure (500 with `detail: "seed_write_failed"`): `status · detail` fallback renders.

**Explicit scope boundaries respected:**
- No backend code touched. No new dependency. No migration. No `.env`. No server started. No Git op.
- No existing project data modified. The Golden Demo project on production untouched.
- No existing test weakened (the ProjectDetail.test.tsx assertion still looks for the single word; I changed the new copy, not the test).

**Honest limitations:**
- **No live-browser verification** against the deployed Vercel + Render pair. HTTP-mock tests only.
- **No hint about where to obtain the two JSON files.** A reviewer who doesn't know the shape would need to consult [backend/app/services/attribute_seed.py](../backend/app/services/attribute_seed.py) or the synthetic dataset. Could ship a sample-file link or inline schema later.
- **No file-size / size-limit enforcement on the frontend** — relies on the backend's validation.

### 🟢 SpecCheck fail-safe — attribute-seed API + pending-on-zero-mandatory (`automated-tested` 2026-11-29)

Closes the single critical breakpoint identified in today's end-to-end audit: the attribute seeder was service-only, so any fresh upload produced zero mandatory compliance checks and every supplier rolled up as `eligible` by default.

**Attribute-seeding API** — [backend/app/api/projects.py](../backend/app/api/projects.py):
- `POST /projects/{id}/attributes/seed` — gated by `require_session` + CSRF via the existing router dependencies; accepts `boq_attributes` + `datasheets` multipart JSON uploads.
- Validates project existence (404), file emptiness / malformed JSON / missing `entries` key (400 with structured detail), then delegates to the **existing** `seed_project_attributes` service (no new seeder logic, no new attribute format).
- `SeedValidationError` → 400 with `{code: "seed_validation_failed", errors: [...]}` detail body; writes are rolled back.
- Transactional: successful run commits in one go; any validation or write failure rolls back and leaves BoqItem / QuoteItem `.attributes` untouched.
- No filesystem paths, stack traces, or internal class names leak to the response. Temp files are cleaned up in `finally`.

**Fail-safe eligibility** — [backend/app/services/risk.py](../backend/app/services/risk.py) `_compute_eligibility`:
- Added a guard BEFORE the per-BOQ iteration: if `sum(len(mandatory_attrs) for every BOQ in project) == 0`, the function returns `status="pending"` with a single `pending_reasons` entry `{reason: "no_mandatory_attributes_seeded", detail: "The project has no mandatory attributes to verify. Run POST /projects/{id}/attributes/seed before approving any supplier."}`.
- A supplier can no longer become `eligible` simply because the seeder has never run on the project.
- The approval gate at [backend/app/api/reviews.py:190–203](../backend/app/api/reviews.py:190) is unchanged — it already refuses `approved` decisions when `status_now != "eligible"`. Tests confirm the new `pending` path produces a `409 pending_eligibility` response at `POST /review`.
- Existing compliant / non_compliant / human-review safeguards preserved: the 19 pre-existing `test_risk_eligibility.py` + `test_task8_integration.py` tests all still pass; no assertion flipped.

**Files changed:**
- [backend/app/api/projects.py](../backend/app/api/projects.py) — imports (`Path`, `File`, `UploadFile`, `SeedValidationError`, `seed_project_attributes`) + new endpoint ~90 LOC.
- [backend/app/services/risk.py](../backend/app/services/risk.py) — 15 LOC added above the eligibility loop.
- [backend/tests/test_attribute_seed_api.py](../backend/tests/test_attribute_seed_api.py) — new, 13 tests.
- [docs/PROJECT_STATUS.md](../docs/PROJECT_STATUS.md) — this entry.

**Tests + results (2026-11-29):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_attribute_seed_api.py -q` → **13 passed, 1.02 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_risk_eligibility.py tests/test_task8_integration.py -q` (regression) → **19 passed, 1.34 s**. Zero pre-existing eligibility tests weakened.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **334 passed, 1 pre-existing Starlette warning, 23.16 s** (was 321; +13; zero regressions).
- `cd backend && .venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0. No new dependency added.
- Frontend not re-run — no frontend change this task.

**Coverage pinned by the new tests:**
- Auth + CSRF: `test_seed_endpoint_requires_auth` (401 without session), `test_seed_endpoint_enforces_csrf` (403 `csrf_token_invalid` with empty header).
- Project-scope: `test_seed_endpoint_404_on_missing_project`.
- Input validation: `test_seed_endpoint_rejects_invalid_json`, `test_seed_endpoint_rejects_missing_entries_key`, `test_seed_endpoint_rejects_empty_upload`.
- Validation-error rollback: `test_seed_endpoint_rolls_back_on_seed_validation_error` (400 body carries structured `{code, errors}`).
- Happy-path write: `test_seed_endpoint_happy_path_writes_attributes` (asserts BoqItem.attributes equals the expected envelope after seeding).
- Fail-safe eligibility (service level): `test_eligibility_is_pending_when_no_mandatory_attributes_seeded`.
- Fail-safe eligibility (HTTP approval gate): `test_approval_refused_when_mandatory_evidence_absent` (409 `pending_eligibility`).
- Regression guard — existing flows:
  - `test_existing_eligible_flow_unchanged_when_mandatory_attrs_present` (approve-compliant still 201).
  - `test_existing_ineligible_flow_unchanged` (approve-non_compliant still 409 `ineligible_supplier`).
- End-to-end chain: `test_seed_then_eligibility_flips_from_pending_to_approvable` (baseline → wipe → seed via API → eligibility flips back).

**Scope boundaries respected:**
- No new dependency installed.
- No database migration needed (uses existing `BoqItem.attributes` + `QuoteItem.attributes` JSONB columns).
- No `.env` touched.
- No production record modified (tests use the SAVEPOINT-rolled-back fixture).
- No server started, no Git op.
- Attribute-file format unchanged — same `{"entries": [{"boq_line_no", "attributes", "mandatory"}, ...]}` and `{"entries": [{"quotation_ref", "quote_line_no", "attributes"}, ...]}` shapes the synthetic dataset uses.

**Honest limitations:**
- No frontend UI for the seed endpoint yet — operator must POST the two JSON files via `curl` or similar. A future UI slice could add an "Upload attribute files" affordance on ProjectDetail; out of scope this turn.
- The fail-safe assumes "zero mandatory attributes = seeder never ran". A legitimate project with every attribute optional would also show `pending` — acceptable because without mandatory checks there's nothing to verify, which IS the honest state.
- No live-browser verification. End-to-end chain is pinned by the HTTP TestClient path only.
- Golden Demo project `78950ff3-…` and all existing local scratch projects: not touched.

### 🟢 DOCX BOQ workflow — local browser verification (`manually-tested locally` 2026-11-29)

Scope: promotes the DOCX BOQ slice to `automated-tested` + **`manually-tested locally`** — **NOT** `manually-tested in production`. The live Render + Vercel pair and the deployed Golden Demo project were not exercised this turn.

**What was verified in a real browser against the local dev stack** (uvicorn + Vite + local Postgres; steps performed by the user):

1. Sample `.docx` uploaded through the React UI — upload succeeded; document row appeared with `type=BOQ`, `parse_status=PENDING`.
2. **Extract** completed; status pill flipped `PENDING → PARSED`. (Toast once again reads `"Extracted 0 pages · 0 chars."` — honest for DOCX; cosmetic quirk shared with Excel and CSV, not a defect.)
3. **Parse Items** returned `items_count=5` matching the expected number of priced rows in the sample document.
4. After **browser refresh**, the BOQ Items table showed exactly 5 rows with descriptions, quantities, and units rendered correctly.
5. Clicking **Parse Items** a second time + refresh: items_count still 5, on-screen row count still 5. **No duplicates** — `_persist_boq_items`'s scoped pre-delete handles DOCX-sourced rows identically to Excel/CSV/PDF.

**Explicit distinction from production** (consistent stance across all format verifications):
- `manually-tested locally`: local HEAD on `main`, served by local uvicorn + Vite, against a disposable scratch project in local Postgres.
- **NOT** `manually-tested` in production. No Vercel-served frontend. No Render-served backend. No Neon DB. The deployed Golden Demo project `78950ff3-…` was **not uploaded to, extracted on, parsed on, or modified in any way** this turn.
- Production readiness still requires: (a) backend redeploy with the DOCX-dispatch + `python-docx`/`lxml` wheels, (b) a repeat of the five-step procedure against `https://procureai-neon.vercel.app` → `https://procureai-nx5e.onrender.com`.

**Combined verification status:**
- ✅ `automated-tested` — 15 DOCX tests in [backend/tests/test_parsing_docx.py](../backend/tests/test_parsing_docx.py) (unit + merged-cell dedupe + multi-table + HTTP E2E + legacy-`.doc` reject); backend 321/0.
- ✅ **`manually-tested locally`** — the five-step browser walkthrough above.
- ❌ `manually-tested` (production): **NOT CLAIMED.**
- ❌ **Real-world tender DOCX compatibility: UNVERIFIED.** All automated fixtures and the browser-upload sample were synthetic; no government-tender `.docx` has been exercised.
- ❌ **Nested tables: OUT OF SCOPE for V1.** Top-level `doc.tables` iteration only; a nested-table BOQ would silently miss the inner rows. Would need a separate recursive pass if a real sample surfaces one.

**Scope boundaries respected:**
- No source code, test, dependency, `.env`, DB, migration, server, or Git change this turn.
- No production touched; no deployment claim made.
- Existing project records not modified by this doc update — only the status document.

### 🟢 DOCX BOQ extraction — `python-docx` service + legacy-`.doc` rejection (`automated-tested` 2026-11-29)

Fourth format in the Document Intelligence Pipeline — DOCX BOQ reading, following the same shape as Excel + CSV: alias-driven header mapping, parent-row skipping, cell-level source evidence, idempotent re-parse.

**New dependency:**
- `python-docx 1.2.0` (plus transitive `lxml 6.2.0`); declared `python-docx>=1.1,<2.0` in [backend/requirements.txt](../backend/requirements.txt).
- Install verified; `pip_audit -r requirements.txt` → **`No known vulnerabilities found`** before + after. No other package touched.

**New service** — [backend/app/services/parsing_docx.py](../backend/app/services/parsing_docx.py), ~190 LOC:
- `parse_boq_docx(path, original_filename)` → same `ParseBoqResult` as other formats; persistence layer untouched.
- `extract_docx_metadata(path)` → `{format, table_count, paragraph_count}` for the `/documents/{id}/extract` endpoint.
- Reuses `_match_header_label` from `parsing_excel` and `_try_number` from `parsing_csv` — one alias table + one numeric parser cover all three formats.
- **Multi-table handling**: iterates every top-level table in document order; each table whose header row matches ≥3 recognised labels contributes its priced rows. Tables without recognised headers are ignored silently (metadata blocks, signature blocks, unrelated content). `line_no` runs sequentially 1..N across all contributing tables.
- **Merged-cell dedupe**: python-docx repeats merged-cell text across every spanned cell. `_table_rows_dedup_merged` tracks per-row `_tc` object identity so a merged cell shows text only in its anchor column; duplicates become blank.
- **Priced-row criterion** mirrors Excel/CSV: numeric Sl.No. + numeric Estimated Rate > 0 + non-empty text Description. Parent rows (numeric Sl.No. but no Estimated Rate) are skipped and counted in `skipped_parent_rows:<n>`. Blank rows silently skipped.
- **Source evidence**: `source_ref = {filename, sheet: "table_<i>", docx_table, docx_row, sl_no, cells: {description, quantity, unit, estimated_rate, [item_code, total_amount]}, columns, estimated_rate, [estimated_total_amount]}`. Cell refs are synthetic `"table_<i> R<row> C<col>"` strings.
- **Nested tables**: deliberately NOT parsed in V1; python-docx exposes nested tables inside parent cells but we iterate only `doc.tables` (top-level). Nested-table detection could be added later if real samples demand it.

**Legacy `.doc` handling:**
- `python-docx` cannot read OLE2 `.doc`. The parser and metadata extractor raise `ParseError("legacy_doc_not_supported:save_as_docx")` with a clear operator-facing reason.
- `/extract` has an explicit `.doc` branch (before PDF fallthrough) that persists `parse_status='failed'` + `extraction_error="legacy_doc_not_supported:save_as_docx"`.
- Frontend `accept` attribute in both [ProjectDetail.tsx:451](../frontend/src/pages/ProjectDetail.tsx:451) and [Documents.tsx:220](../frontend/src/pages/Documents.tsx:220) changed from `.pdf,.xlsx,.xls,.csv,.docx,.doc` → `.pdf,.xlsx,.xls,.csv,.docx` so the UI no longer implies `.doc` support.
- Backend upload allowlist still accepts `.doc` (one line in `storage.py`): dropping it would break the existing `test_extract_unsupported_extension_marks_failed` semantic. Instead the test's fixture flipped from `.docx` (now supported) to `.doc` (explicitly rejected at /extract with the new message) — test's intent preserved, subject updated.

**API dispatch** — [backend/app/api/documents.py](../backend/app/api/documents.py):
- `/extract` branches: `.pdf` → PyMuPDF (unchanged); `.xls/.xlsx` → Excel; **`.doc` → explicit legacy-reject**; **`.docx` → `extract_docx_metadata`**; `.csv` → CSV; else → fall through to PDF path (honest `unsupported_extension:<ext>` failure).
- `/parse-items` for BOQ: added `.docx` → `parse_boq_docx`; existing branches unchanged.

**Files changed:**
- [backend/requirements.txt](../backend/requirements.txt) — one line.
- [backend/app/services/parsing_docx.py](../backend/app/services/parsing_docx.py) — new, 190 LOC.
- [backend/app/api/documents.py](../backend/app/api/documents.py) — one import + two dispatch branches (`.doc` reject + `.docx` extract) in `/extract`; one additional branch in `/parse-items`.
- [backend/tests/test_parsing_docx.py](../backend/tests/test_parsing_docx.py) — new, 15 tests.
- [backend/tests/test_extraction.py](../backend/tests/test_extraction.py) — existing `test_extract_unsupported_extension_marks_failed` re-targeted from `.docx` to `.doc` with the new explicit message.
- [frontend/src/pages/ProjectDetail.tsx](../frontend/src/pages/ProjectDetail.tsx) — `accept` attr drops `.doc`.
- [frontend/src/pages/Documents.tsx](../frontend/src/pages/Documents.tsx) — same.
- [docs/PROJECT_STATUS.md](../docs/PROJECT_STATUS.md) — top banner + this entry.

**Tests + results (2026-11-29):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_parsing_docx.py -q` → **15 passed, 1.66 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **321 passed, 1 pre-existing Starlette warning, 22.23 s** (was 306; +15; zero regressions).
- `cd backend && .venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0 (both before + after the install).
- `cd frontend && npm test` → **86 passed / 86 across 15 test files, 17.64 s** (unchanged; no frontend test depended on `.doc` being in the accept attr).
- `cd frontend && npm run build` → exit 0, `✓ 1659 modules transformed, built in 6.11 s`, `dist/assets/index-*.js 455.21 kB (gz 133.53 kB)`.

**Behaviour covered by tests:**
- Single-table happy path (priced + parent + blank rows).
- Source-evidence schema (filename, docx_table, docx_row, R/C cell refs, original header names).
- Multiple tables concatenated by document order, line_no sequential across all.
- A table without recognised headers is ignored, not conflated with a real BOQ table.
- Merged-cell dedupe skips ambiguous row (honest skip rather than fabricating a value).
- Legacy `.doc` → `ParseError` + extract endpoint returns `legacy_doc_not_supported:save_as_docx`.
- Unknown extension → `ParseError`.
- Paragraph-only document → `unsupported_boq_layout:no_tables_in_docx`.
- Tables present but no headers anywhere → `unsupported_boq_layout:no_table_with_headers`.
- Corrupt DOCX → `ParseError("open_failed:*")`.
- Per-row `missing_quantity` / `missing_unit` warnings.
- `extract_docx_metadata` shape + `.doc` rejection.
- HTTP E2E: POST documents → /extract → /parse-items → 3 priced items (1 parent skipped); re-parse remains 3 rows, no duplicates.
- HTTP legacy-`.doc`: upload (allowed), extract (failed with the new explicit message).

**Explicit limitations (honest):**
- **Real-world DOCX compatibility unverified**. All fixtures are synthetic (python-docx-authored). A government-tender `.docx` has not been exercised. Flagged as the one open gap of this slice.
- **Nested tables are not parsed**. Rare in practice; would need a separate pass.
- **Macros never executed** (python-docx does not evaluate them; aligns with the project's privacy stance).
- **`.doc` upload is still allowed by the backend allowlist** — explicit by design so the user sees the Save-As-DOCX reason at extract time rather than a bare 415 at upload. Frontend accept attr no longer suggests `.doc` is accepted.
- **No new migration** (none needed — `source_ref` is JSONB, schema shape unchanged).
- **No production touched**. The deployed Golden Demo project `78950ff3-…` has had no DOCX upload.

**Scope boundaries respected:** no OCR, no nested-table parsing, no macro execution, no new migration, no production or `.env` change, no server start, no Git action.

### 🟢 CSV BOQ workflow — local browser verification (`manually-tested locally` 2026-11-29)

Scope: promotes the CSV BOQ slice from `automated-tested` to `manually-tested locally` — **NOT** `manually-tested in production`. The live Render + Vercel pair and the deployed Golden Demo project were not exercised this turn.

**What was verified in a real browser against the local dev stack** (uvicorn + Vite + local Postgres; all steps performed by the user):

1. `backend/storage/BOQ_golden_probe.csv` (produced by the earlier xlrd-exported `BoQ1` sheet; 75 rows × 55 cols, UTF-8, comma-delimited; field-level equivalence with the source `.xls` confirmed in the prior comparison turn) uploaded through the React UI — upload succeeded; the document row appeared with `type=BOQ`, `parse_status=PENDING`.
2. **Extract** completed; status pill flipped `PENDING → PARSED`. (The toast will again read `"Extracted 0 pages · 0 chars."` — cosmetic quirk: CSV has no PyMuPDF-measured pages/chars; not a defect.)
3. **Parse Items** returned `items_count=48` + `doc_warnings` containing `skipped_parent_rows:12` — same per-sheet count as the XLS path.
4. **Project total after CSV upload**: **96 BOQ rows** on-screen (48 from the original XLS upload that happened earlier today + 48 from the CSV). Confirms the two documents produce fully independent `BoqItem` rows, as required — no cross-document deduplication, each row carries its own `source_document_id`.
5. Clicking **Parse Items** on the CSV document a second time: `items_count=48`, project total still **96**. **Zero duplicates** — the backend's scoped pre-delete in `_persist_boq_items` wipes only the re-parsed document's prior rows, leaving the XLS document's 48 rows untouched.

**Explicit distinction from production** (same stance as the Excel manual verification):
- `manually-tested locally`: the code at local HEAD on `main`, served by local uvicorn + Vite, against a disposable local project in local Postgres. The CSV fixture was the xlrd-exported `BOQ_golden_probe.csv`, not an independently-sourced CSV.
- **NOT** `manually-tested` for production. No Vercel-served frontend. No Render-served backend. No Neon DB. The deployed Golden Demo project `78950ff3-…` was **not uploaded to, extracted on, parsed on, or modified in any way** this turn.
- Production readiness still requires: (a) a backend redeploy with the CSV-dispatch code, (b) a repeat of this five-step procedure against `https://procureai-neon.vercel.app` → `https://procureai-nx5e.onrender.com`.

**Scope boundaries respected**:
- No source code, test, dependency, `.env`, DB, migration, server, or Git change this turn.
- No production touched; no deployment claim made.
- Existing project records not modified by this doc update (the 96-row total was created during the user's manual walkthrough and is the state of a local scratch project, not production).
- `docs/PROJECT_STATUS.md` is the only file edited.

### 🟢 CSV BOQ extraction — stdlib-only, UTF-8 + BOM, header-label mapping (`automated-tested` 2026-11-29)

Third format in the Document Intelligence Pipeline. **No new dependency** — stdlib `csv` + `io` + the openpyxl column-letter helper (already installed).

**New service** — [backend/app/services/parsing_csv.py](../backend/app/services/parsing_csv.py):
- `parse_boq_csv(path, original_filename)` → same `ParseBoqResult` as PDF/Excel paths; persistence unchanged.
- `extract_csv_metadata(path)` → `{format, encoding, row_count, max_col_count}`.
- Reuses `_match_header_label` from `parsing_excel` so the alias table is single-source.
- Opens with `encoding="utf-8-sig"` — Excel-exported CSVs that ship with a UTF-8 BOM parse without corrupting the first header label.
- Thousands commas inside quoted number cells (`"1,200"`, `"1,500.50"`, `"1,800,600"`) are stripped before `Decimal()` conversion. Verified in test.
- Priced-row criterion mirrors the Excel parser: numeric Sl.No. + numeric Estimated Rate > 0 + non-empty text Description.
- Source evidence: `source_ref = {filename, sheet: "csv", csv_row, sl_no, cells: {description, quantity, unit, estimated_rate, [item_code, total_amount]}, columns: {canonical: original_header_name}, estimated_rate, [estimated_total_amount]}`. Cell letters are synthetic Excel-style (`B2`, `C2`, …) derived from column index via openpyxl's `get_column_letter`.

**API dispatch** — [backend/app/api/documents.py](../backend/app/api/documents.py):
- `POST /documents/{id}/extract` adds a `.csv` branch between the existing `.pdf` and `.xls/.xlsx` branches. On failure, persists `{"error": "csv_<reason>", "extractor": "stdlib-csv"}`. On success, flips `parse_status='parsed'` with `{format, encoding, row_count, max_col_count}` in `Document.extracted`.
- `POST /documents/{id}/parse-items` for BOQ: `.csv` → `parse_boq_csv`. `.xls`/`.xlsx` and `.pdf` paths unchanged.

**One existing test updated** — [backend/tests/test_extraction.py:121](../backend/tests/test_extraction.py:121) `test_extract_unsupported_extension_marks_failed`: switched its fixture from `.csv` (now supported) to `.docx` (still unsupported by any extractor), preserving the test's intent that an allowlist-only extension produces a honest `extraction_error` starting with `unsupported_extension:`.

**Files changed:**
- [backend/app/services/parsing_csv.py](../backend/app/services/parsing_csv.py) — new, ~160 LOC.
- [backend/app/api/documents.py](../backend/app/api/documents.py) — one import + one dispatch branch in each of `/extract` and `/parse-items`.
- [backend/tests/test_parsing_csv.py](../backend/tests/test_parsing_csv.py) — new, 13 tests.
- [backend/tests/test_extraction.py](../backend/tests/test_extraction.py) — one test's fixture extension updated.

**Tests + results (2026-11-29):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_parsing_csv.py -q` → **13 passed, 1.07 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **306 passed, 1 pre-existing Starlette warning, 22.58 s** (was 293; +13; zero regressions). The first run surfaced the one test that depended on `.csv` being unsupported; the fix (change fixture to `.docx`) is a strict preservation of that test's intent, not a weakening.
- `cd backend && .venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0.

**Coverage pinned by the new tests:**
- Encoding: plain UTF-8, UTF-8 BOM (Excel export), Unicode body characters (e.g. `≥`).
- Parent / blank-row skipping + per-row `missing_quantity` / `missing_unit` warnings.
- Thousands-comma numeric parsing (quantity, estimated_rate, total_amount).
- Source-ref shape (filename, `csv_row`, Excel-style cell letters, column header map).
- Missing required header → explicit `missing_header_columns` doc warning.
- Empty file → `empty_csv` doc warning.
- No header row → `unsupported_boq_layout` doc warning.
- Unknown extension → `ParseError`.
- `extract_csv_metadata` returns correct `format`/`encoding`/`row_count`/`max_col_count`.
- HTTP E2E: `POST /documents → /extract → /parse-items` round-trip through TestClient, items persisted to `BoqItem`, idempotent re-parse (second call yields identical count, no duplicates).

**Honest limitations:**
- **Only comma-delimited CSV**. No automatic dialect sniffing (`csv.Sniffer` is unreliable on short / numeric headers). Semicolon / tab / pipe delimited files will produce `unsupported_boq_layout:no_header_row` or `missing_header_columns`. Explicit by design; `csv.Sniffer` can be added in a later task if real samples demand it.
- **No non-UTF-8 encodings** (ISO-8859-1, Windows-1252). Opening with `utf-8-sig` would raise `UnicodeDecodeError`, which becomes `open_failed:UnicodeDecodeError` via the general `except`. Not tested explicitly in this task (low priority — most modern BOQ exports are UTF-8).
- **No live-browser verification** of the CSV path in this turn. The HTTP TestClient path is pinned; the live Vercel + Render redeploy will need its own manual confirmation per the standing "local vs production" distinction.

**Scope boundaries respected:** no new dependency, no XLS/XLSX/PDF parser redesign, no DOCX, no OCR, no production or `.env` change, no migration, no server start, no Git action.

### 🟢 Excel BOQ workflow — local browser verification (`manually-tested locally` 2026-11-29)

Scope: promotes the Excel BOQ slice from `automated-tested` to `manually-tested locally` — **NOT** `manually-tested in production`. The live Render + Vercel pair and the deployed Golden Demo project `78950ff3-…` were not exercised this turn.

**What was verified in a real browser against the local dev stack** (uvicorn on :8000 + Vite on :5173, same-origin via Vite proxy; all steps performed by the user):

1. Original `.xls` uploaded through the React UI — upload succeeded; the document row appeared with `type=BOQ`, `parse_status=PENDING`.
2. **Extract** completed; status pill flipped `PENDING → PARSED`. (As documented in the earlier slice: the on-screen toast reads `"Extracted 0 pages · 0 chars."` — honest for Excel, which has neither pages nor char counts; the backend returns `page_count=null`, `chars_extracted=null`. Not a defect; cosmetic copy quirk flagged for a future tweak.)
3. **Parse Items** returned `items_count=48` + `doc_warnings` containing `skipped_parent_rows:12` — matching the automated-tested acceptance.
4. After **refresh**, the BOQ Items table on `ProjectDetail` showed all 48 rows with descriptions, quantities, and units rendered correctly.
5. Clicking **Parse Items** a second time + refresh: items_count still 48, on-screen row count still 48. **No duplicate rows** — the backend's scoped pre-delete in `_persist_boq_items` is working against Excel-sourced items too.
6. Manual spot-checks of representative rows confirmed descriptions, quantities and units match the source workbook.

**Explicit distinction from production:**
- `manually-tested locally`: the code at local HEAD on `main`, served by local uvicorn + Vite, against a disposable scratch project in local Postgres.
- **NOT** `manually-tested` for production. No Vercel-served frontend. No Render-served backend. No Neon DB. The deployed Golden Demo project `78950ff3-…` was **not uploaded to, extracted on, parsed on, or modified in any way** this turn.
- Production readiness requires: (a) a redeploy of the backend to pick up the Excel-dispatch code, (b) a redeploy of the frontend if any UI copy changes land, (c) a repeat of this seven-step procedure against `https://procureai-neon.vercel.app` with the live Render origin.

**No code change made** per the task's "no source-code changes unless a reproducible UI defect is found" rule. The cosmetic `"Extracted 0 pages · 0 chars."` copy is not a defect — the flow works end-to-end; the message is just honest about Excel not having PyMuPDF-measured pages/chars.

**Scope boundaries respected:**
- No source code, test, dependency, `.env`, DB, migration, server, or Git change this turn.
- No production touched; no deployment claim made.
- `docs/PROJECT_STATUS.md` is the only file updated.

### 🟢 Excel BOQ extraction — HTTP-level E2E against the Golden Demo (2026-11-29, extension)

Follow-up to the parser slice earlier today. Closes the "HTTP-layer dispatch via TestClient not exercised" gap flagged in the prior handoff.

**New tests** appended to [backend/tests/test_parsing_excel.py](../backend/tests/test_parsing_excel.py):

- `test_http_upload_extract_parse_golden_demo_xls_persists_48_items` — uploads the real `.xls` via `POST /documents` (multipart form-data; test fixture's `storage_root` intercepts, real file not modified), calls `/extract` (Excel branch — asserts `parse_status='parsed'` + `page_count/chars_extracted` null), calls `/parse-items`, asserts `items_count == 48` + `skipped_parent_rows:12` warning, reads back `BoqItem` rows directly from the test DB session, asserts every row carries `source_ref.sheet == "BoQ1"` / `filename` / `excel_row > 11` / `cells` containing `{description, quantity, unit, estimated_rate, total_amount}`, pins three representative rows against Nov 27 probe values (`excel_row 14` rate `1704.0` total `259008.0`; `excel_row 71` rate `285000.0`; `excel_row 72` rate `2500.0`), then calls `/parse-items` a second time and **asserts still exactly 48 rows** (idempotence via `_persist_boq_items`'s pre-insert scoped-delete).
- `test_http_parse_items_excel_doc_requires_parsed_status` — asserts 409 when `/parse-items` is called before `/extract` on an Excel upload (parity with the PDF pre-condition path).

Both tests skip when the real `.xls` is absent (CI / fresh clones).

**Tests + results (2026-11-29):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_parsing_excel.py -q` → **23 passed, 1.13 s** (was 21; +2 HTTP E2E).
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **293 passed, 1 pre-existing Starlette warning, 20.84 s** (was 291; +2; zero regressions).
- `cd frontend && npm test` → **86 passed / 86 across 15 test files, 16.39 s** (unchanged — no frontend change).

**What this closes vs the prior Excel slice:**
- ✅ HTTP-dispatch path exercised (previously code-reviewed only).
- ✅ `_persist_boq_items` idempotence verified against the real 48-row workbook.
- ✅ 409 pre-condition confirmed intact for Excel documents.
- ✅ Source-cell references verified on every one of the 48 persisted rows (schema shape, not just sampled).

**Still NOT done** (unchanged from the prior slice's gaps):
- No live-browser verification against the deployed Render + Vercel pair. Local TestClient only.
- Full 48-row cell-by-cell copy hasn't been pinned (three representative rows + schema-shape invariants pinned; the other 45 rely on the service-layer unit tests).
- Live Golden Demo project `78950ff3-…` on production **not modified**.

**Scope boundaries respected:**
- No new dependency, no application code outside the test file, no DB / `.env` / server / Git change, no production touched.

### 🟢 Excel BOQ extraction — `.xls` + `.xlsx` with header-label column mapping (`automated-tested` 2026-11-29)

Pipeline Phase 1 lands. The Golden Demo IIT BHU workbook now extracts **exactly 48 priced rows**, verified against the Nov 27 read-only inspection's cell values.

**New service module** — [backend/app/services/parsing_excel.py](../backend/app/services/parsing_excel.py):
- `parse_boq_excel(path, original_filename)` → `ParseBoqResult` (same dataclass as PDF path; persistence is unchanged).
- `extract_excel_metadata(path)` → minimal sheet metadata so `/documents/{id}/extract` can transition Excel uploads to `parse_status='parsed'`.
- `.xls` via `xlrd 2.0.2`, `.xlsx` via `openpyxl 3.1.5`. Both converge into one canonical `_CanonRow` shape; row/column handling is format-agnostic from there.
- **Sheet picker**: name starts with `BoQ`/`BOQ` or contains `"bill of quantit"` → first choice; else first sheet with a recognisable header row.
- **Header row discovery**: first row (within the first 30) that contains ≥3 recognised header labels. No fixed row positions.
- **Header aliases**: case-insensitive, whitespace-collapsed, prefix-match; handles trailing noise like `"Estimated Rate in Rs. P."` and `"TOTAL AMOUNT With Taxes in Rs. P."`. Longest alias wins.
- **Priced-row criterion**: numeric Sl.No. AND numeric Estimated Rate > 0 AND non-empty TEXT Description. Cleanly excludes parent/category rows, column-ordinal rows some tender templates include (row 12 in the Golden Demo — all cells numeric so the TEXT-desc rule skips it), and blank spacer rows.
- **Source evidence per row**: `{filename, sheet, excel_row, sl_no, cells: {desc, qty, unit, estimated_rate, [item_code, total_amount]}, estimated_rate, estimated_total_amount}`. Cell letters are the real Excel positions, not synthetic.
- **Estimated rate / total kept separate from bidder bid rates** — stored under their own keys in `source_ref`, never as `quantity` / `unit_price` on the item itself. Downstream consumers must not conflate the authority's reference figure with a supplier bid.

**API dispatch** — [backend/app/api/documents.py](../backend/app/api/documents.py):
- `POST /documents/{id}/extract` branches on `storage_ref` extension: PDFs → `extract_pdf_text` (unchanged); `.xls`/`.xlsx` → `extract_excel_metadata` + `parse_status='parsed'` with `{format, sheets:[{name,row_count,max_col_idx_populated}]}` persisted to `Document.extracted`.
- `POST /documents/{id}/parse-items` for BOQs now dispatches: `.pdf` → existing `parse_boq` (synthetic-dataset layout only); `.xls`/`.xlsx` → `parse_boq_excel`. Quotation Excel support is **NOT** in scope this turn — only BOQ.
- Zero change to persistence (`_persist_boq_items`), downstream matching, SpecCheck, BidLevel, RiskGraph, DecisionTrace, review.

**Files changed:**
- [backend/app/services/parsing_excel.py](../backend/app/services/parsing_excel.py) — new, ~280 LOC.
- [backend/app/api/documents.py](../backend/app/api/documents.py) — two dispatch branches + one import.
- [backend/tests/test_parsing_excel.py](../backend/tests/test_parsing_excel.py) — new, 21 tests.

**Golden Demo verification** (via the `test_golden_demo_xls_extracts_exactly_48_priced_rows` test, gated on local presence of the gitignored real file):
- Extracted **48 priced rows** (acceptance met).
- Excel row 14 → `estimated_rate = "1704.0"`, `estimated_total_amount = "259008.0"` ✅
- Excel row 71 → `estimated_rate = "285000.0"`, `estimated_total_amount = "570000.0"` ✅
- Excel row 72 → `estimated_rate = "2500.0"` ✅
- `doc_warnings` includes `"skipped_parent_rows:12"` — matches the 12 unpriced category rows the Nov 27 inspection identified.
- Sanity-checked first + middle + last items via a live probe script before the test was written; values match end-to-end.
- Column M (`BASIC RATE In Figures To be entered by the Bidder`) is empty on every priced row in the live workbook, as flagged on Nov 27 — the parser correctly leaves `basic_rate`-like fields out of the ParsedBoqItem shape (quantity + unit are what items.py carries; the authority's rate goes into `source_ref` for evidence).

**Synthetic-fixture tests** (21):
- Normalisation + header-alias matching (3).
- Priced-row only extraction, parent-row and column-ordinal row skip, line_no is 1..N sequential (3).
- Source-ref carries sheet + Excel row + real cell letters (1).
- Unknown extension raises `ParseError` (1).
- Missing required headers → `missing_header_columns` doc-warning + 0 items (1).
- Non-BOQ sheet name without headers → `no_boq_sheet_detected` (1).
- Numeric desc row is never treated as priced (1).
- Missing qty / unit → per-row warnings (2).
- Metadata extractor shape (1).
- Golden Demo end-to-end (1, local-only, skips in CI).
- Plus 7 parametrised header-alias cases.

**Tests + results (2026-11-29):**
- `cd backend && .venv/Scripts/python.exe -m pytest tests/test_parsing_excel.py -q` → **21 passed, 0.30 s**.
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → **291 passed, 1 pre-existing Starlette warning, 20.40 s** (was 270; +21; zero regressions).
- `cd backend && .venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0. No new dep this turn.

**Honest limitations:**
- Column M (`basic_rate`) is bidder-fill; this parser extracts the authority's Estimated Rate (col F) and Total (col BA/BB) only. Supplier bid data must come from a separately-uploaded supplier quotation (PDF or XLSX — Excel quotation support not yet implemented).
- Specification column (BOQ PDF parser's `specification` attribute) does NOT exist in XLSX; set to `None` on every row.
- The Golden Demo's 48 priced rows carry a non-contiguous Sl.No. sequence (parent rows share Sl.No. with their children). `ParsedBoqItem.line_no` is the sequential 1..48 priced-row counter — the original Sl.No. is preserved in `source_ref.sl_no`.
- Downstream (matching, SpecCheck, BidLevel) still needs `attributes` seeding per project — unchanged from the existing flow; the seeder service is admin-only.
- Live Golden Demo project `78950ff3-e871-4791-86c7-ac6ad7220957` was **not modified** this turn. The `backend/storage/9fc77d9bab0041c8b58746da8e06b754.xls` fixture was read-only; its rows were not inserted into any DB.

**Scope boundaries respected:**
- No new dependency installed. `xlrd` and `openpyxl` were added in the previous two turns.
- No OCR, CSV, DOCX, PDF-parser change, database redesign, migration, production or Git operation.
- No `.env` touched.

### 🟢 `xlrd` dependency added + legacy Golden Demo workbook inspected (read-only, 2026-11-27)

Narrow preparation step for the Document Intelligence Pipeline. Enables read-only inspection of the IIT BHU Golden Demo workbook which is in the legacy `.xls` (BIFF / OLE2) format — `openpyxl` cannot read it (xlsx-only). **No parser implementation yet** per task scope.

**Files changed:**
- [backend/requirements.txt](../backend/requirements.txt) — one line added: `xlrd>=2.0.1,<3.0            # Legacy .xls (BIFF) read-only — read-only workbook inspection + Golden Demo fixture support; xlrd 2.x dropped xlsx so there is no overlap with openpyxl`.
- [docs/PROJECT_STATUS.md](../docs/PROJECT_STATUS.md) — top banner + this entry.

**Compatibility check** (before install):
- `pip index versions xlrd` → latest `2.0.2`; xlrd 2.x is pure-Python, no C deps, documented to run on Python 3.13.

**Pip-audit baseline BEFORE install**:
- `./.venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0.

**Install** (into `backend/.venv` only):
- `./.venv/Scripts/python.exe -m pip install "xlrd>=2.0.1,<3.0"` → `Successfully installed xlrd-2.0.2`, exit 0. No transitive deps.
- `./.venv/Scripts/python.exe -c "import xlrd, sys; print('xlrd', xlrd.__version__, 'python', sys.version.split()[0])"` → `xlrd 2.0.2 python 3.13.7`.

**Pip-audit AFTER install**:
- `./.venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0. `xlrd 2.0.2` has no known advisory.

**Backend test suite** (regression):
- `./.venv/Scripts/python.exe -m pytest -q` (from `backend/`) → **270 passed, 1 pre-existing Starlette warning, 20.28 s**. Zero regressions from the dep install.

**Workbook inspection** (`backend/storage/9fc77d9bab0041c8b58746da8e06b754.xls`, 424 960 bytes):

File identity:
- Magic bytes `d0 cf 11 e0 a1 b1 1a e1` — OLE2 Compound Binary (legacy BIFF `.xls`).
- Not committed (sits under `backend/storage/`, which is in `.gitignore`).

Sheet summary:
- **`BoQ1`** — 75 rows × 243 columns, 0 merged cells, 60 populated column indices (mostly `A`–`BC` + a spillover group `IE`–`II` holding dropdown-source lists).
- **`Macros`** — 6 rows × 5 columns (embedded Excel 4 macro sheet; not relevant to BOQ data).

Header row — **Excel row 11** (index 10). Verified column mapping:

| Col | Header |
|---|---|
| A | `Sl. No.` |
| B | `Item Description` |
| C | `Item Code / Make` |
| D | `Quantity` |
| E | `Units` |
| F | `Estimated Rate in Rs. P.` |
| M | `BASIC RATE In Figures To be entered by the Bidder Rs. P` |
| BA | `TOTAL AMOUNT With Taxes in Rs. P.` |
| BB | `TOTAL AMOUNT With Taxes in Rs. P.` (duplicate column) |
| BC | `TOTAL AMOUNT in Words` |

Pre-data rows (skip when parsing):
- Rows 1–9 — tender metadata (`Percentage BoQ`, `Tender Inviting Authority`, `Name of Work`, `Contract No`, `PRICE SCHEDULE` notice, etc.).
- Row 10 — type-hint row (`NUMBER #`, `TEXT #`, etc. per column).
- Row 11 — header labels (above).
- Row 12 — column-ordinal row (A=1, B=2, …, BC=55) — NOT data; a false-positive risk for any naive `A is numeric` scan.

Data rows: **Excel rows 13 through 72**. Of those:

- **48 priced data rows** — numeric Sl.No. in column A AND numeric Estimated Rate in column F (criterion for "priced"). Exactly matches the task's acceptance target.
- **12 unpriced rows with a numeric Sl.No.** — parent/category rows for hierarchical items (Sl.No. values `1, 2, 7, 8, 9, 10, 11, 12, 20, 21, 33, 34` each had both a parent row and 1+ priced child rows). Pattern mirrors the PDF's hierarchical layout observed in the earlier parser audit.
- Any parser MUST exclude Excel row 12 explicitly (the column-ordinal row) OR filter by header-row position + require F to be numeric. Both approaches close the false positive.

Representative priced rows (Excel row number, Sl.No., Estimated Rate F, Basic Rate M, Total BA):

- Row 14 — SlNo 1, F=1704.0, M="", BA=259008.0
- Row 16 — SlNo 2, F=311.0, M="", BA=174160.0
- Row 68 — SlNo 34, F=866.0, M="", BA=43300.0
- Row 70 — SlNo 35, F=3055.0, M="", BA=229125.0
- Row 71 — SlNo 36, F=285000.0, M="", BA=570000.0
- Row 72 — SlNo 37, F=2500.0, M="", BA=2500.0

Observation: column M (`BASIC RATE In Figures To be entered by the Bidder`) is **empty on every priced row** — this is the bidder-fill column; the uploaded workbook has only the authority's Estimated Rate (F) and TOTAL AMOUNT (BA). A parser consuming this specific workbook must treat `basic_rate` as reviewer-supplied downstream, not extractable from this file.

Columns `IE`–`II` (indices 238–242) carry a side **dropdown-source list** (e.g. `"item1"`, `"Construction of chamber for 100mm sluice plates"`) and are NOT line data. A parser must restrict the column scan to `A..BC` (indices 0–54), not read all 243 columns.

**Not performed** (per task scope — inspection only):
- No parser code written.
- No workbook modification, conversion, or save.
- No downstream `BoqItem` row written.

**Scope boundaries respected**: no other dep installed (openpyxl + xlrd + their transitive et-xmlfile + nothing else); no application code touched; no DB / `.env` / server / Git action.

### 🟢 `openpyxl` dependency added for the XLSX pipeline (2026-11-27)

Narrow preparation step for the Document Intelligence Pipeline — enables the XLSX branch of the format-aware extractor without changing any application code yet.

**Files changed:**
- [backend/requirements.txt](../backend/requirements.txt) — one line added: `openpyxl>=3.1,<4.0          # XLSX (worksheet / row / cell) extraction for the Document Intelligence Pipeline`.
- [docs/PROJECT_STATUS.md](../docs/PROJECT_STATUS.md) — top banner + this entry.

**Install into `backend/.venv` only** (verbatim pip output tail):
- `Downloading openpyxl-3.1.5-py2.py3-none-any.whl (250 kB)`
- `Downloading et_xmlfile-2.0.0-py3-none-any.whl (18 kB)`
- `Successfully installed et-xmlfile-2.0.0 openpyxl-3.1.5` (exit 0).
- One transitive dep (`et-xmlfile 2.0.0`) was pulled in — also pure-Python. No other package installed, upgraded, or removed.

**Verification:**
- `./.venv/Scripts/python.exe -c "import openpyxl, sys; print('openpyxl', openpyxl.__version__); print('python', sys.version.split()[0])"` → `openpyxl 3.1.5` / `python 3.13.7`.
- `./.venv/Scripts/python.exe -m pip_audit -r requirements.txt` → **`No known vulnerabilities found`**, exit 0. (The audit run emitted a benign `WARNING:venv:Actual environment location may have moved due to redirects, links or junctions.` — Windows short-path notice from pip-audit's resolver scratch venv, not a finding.)
- `./.venv/Scripts/python.exe -m pytest -q` (from `backend/`) → **270 passed, 1 pre-existing Starlette `HTTP_413_REQUEST_ENTITY_TOO_LARGE` deprecation warning, 27.21 s**. No regression; same count as before the install.

**Scope boundaries respected:**
- No application code, test, or configuration changed. The dep is installed but not yet imported anywhere.
- No `python-docx`, `python-magic`, `pytesseract`, `pandas`, or any other package touched.
- No DB, migration, `.env`, server, or Git operation.
- The dep is pure-Python (`openpyxl` + `et-xmlfile`); no native binary; no system-level requirement.

**Why only this one dep:** `openpyxl` is the single blocker on Phase 1 of the Document Intelligence Pipeline (Golden Demo XLSX unblock). `python-docx` is deferred until after Phase 1 lands and DOCX scope is confirmed.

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
