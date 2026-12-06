# T31 — Legacy Organization Ownership — Classification Report

**Source DB:** `procureai_t31_migration_test` on `127.0.0.1:5544` (read-only).
**Date:** 2026-12-05.
**Only buyer organization present:** `test1` — `5e9ef50e-b157-4670-a2e1-bd593aeba745`.
**Platform organization present:** `0627ef57-2d66-4e76-978c-17de60aba87d` (not a legacy-row owner).
**No supplier-kind organizations exist.** No `app_user` rows. No `organization_membership` rows.

---

## Why nothing is VERIFIED

The pre-T31 schema (migration head `20261122_0006` at the time these rows
were written) has **no row-level attribution columns** on `project`,
`supplier`, or `document`:

- No `created_by`, `owner_id`, or `tenant_id`.
- No link to a user, session, or request.
- `document.extracted` carries parser metadata only (extractor version,
  extracted_at, warnings) — not an uploader.
- Multi-tenancy was explicitly listed as "Not yet decided" in
  `docs/DATABASE.md`.

The timing — all 6 projects were created **before** the only buyer
organization (`test1`, created 2026-12-04) existed — means the original
writers could not have been members of `test1` at write time. `test1`
is a plausible after-the-fact owner only by business choice, not by
evidence. Rule #4 (never invent) and rule #3 (don't auto-assign)
therefore keep every row below out of VERIFIED.

The only cross-row evidence available is **`quote_item.supplier_id`**,
which pins each supplier to the projects whose quotations cited it.
That is a *cross-reference*, not an ownership claim: under the A8
"buyer-owned vendor-master" rule the supplier's `organization_id` is
whichever buyer added the supplier to their vendor master — and the
schema does not store that either.

---

## Projects (6) — classification

| # | project_id | name | description | status | created_at | doc count | classification | plausible owner |
|---|---|---|---|---|---|---|---|---|
| 1 | `92b4b8ce-ae15-47c4-8d85-0e69bfe34451` | `xyz` | `zzzzz` | in_review | 2026-11-22 | 7 | **NEEDS CONFIRMATION** | `test1` |
| 2 | `cd6c98b8-eb7a-45a4-968a-c610ef22c80e` | `reviewer-identity-probe` | Temporary reviewer identity E2E verification | draft | 2026-11-24 | 2 | **NEEDS CONFIRMATION** | `test1` |
| 3 | `0c3e3cbc-b050-4832-8056-79226ebdc03c` | `iit` | — | draft | 2026-11-27 | 2 | **NEEDS CONFIRMATION** | `test1` |
| 4 | `8e19d060-b7f8-40be-a280-17e2b6a6f1bf` | `Golden XLS Browser Probe` | test project | draft | 2026-11-29 | 2 | **NEEDS CONFIRMATION** | `test1` |
| 5 | `9fb2f79d-5ce0-42d1-b5ca-a75e9c1c383d` | `test new` | — | draft | 2026-11-29 | 1 | **NEEDS CONFIRMATION** | `test1` |
| 6 | `151135bc-2755-44b4-a527-4e34b1895a80` | `test 2` | — | draft | 2026-11-29 | 3 | **NEEDS CONFIRMATION** | `test1` |

**Business-owner question:** are all 6 of these developer/test projects
meant to be absorbed under the single buyer organisation `test1`? If
yes, the operator fills every `organization_id` cell in `projects.csv`
with `5e9ef50e-b157-4670-a2e1-bd593aeba745`. If **any** of them is
meant for a different buyer, that buyer must be created in
`organization` first (today only `test1` exists).

Every project name looks like developer scratch work (`xyz`,
`reviewer-identity-probe`, `Golden XLS Browser Probe`, `test new`,
`test 2`, lowercase `iit`); none ties to a named external customer.

---

## Suppliers (4) — classification (A8: buyer-owned vendor-master)

| # | supplier_id | name | created_at | appears in quotations of | classification | plausible owner |
|---|---|---|---|---|---|---|
| 1 | `0d0d38c7-ba40-4fe3-b4bb-e28e53d20384` | Meridian | 2026-11-22 | `xyz` (14 QIs), `reviewer-identity-probe` (14 QIs) | **NEEDS CONFIRMATION** | `test1` |
| 2 | `05f7ebc5-4347-41e0-8720-fc61c6c1aac5` | Northstar | 2026-11-22 | `xyz` (14 QIs) | **NEEDS CONFIRMATION** | `test1` |
| 3 | `91eb1b94-1227-4fa0-bcad-404ad8067aff` | Volteq | 2026-11-22 | `xyz` (15 QIs) | **NEEDS CONFIRMATION** | `test1` |
| 4 | `4bb9c28b-1530-43dd-a012-ba351f04e215` | Demo Electrical Supplies | 2026-11-29 | `test 2` (5 QIs) | **NEEDS CONFIRMATION** | `test1` |

Each supplier appears in `quote_item` rows for one or more legacy
projects. Under the A8 rule the supplier's `organization_id` is the
buyer who owns the vendor-master entry. With only one buyer in the
database, that buyer is `test1` by elimination — **but the database
does not record which buyer added each supplier**, so the mapping is
NEEDS CONFIRMATION, not VERIFIED. If a second buyer is added later and
you want them to share this vendor master, each supplier still needs
to be stamped to exactly one owner — the mapping is 1:1 by schema.

**Reminder (not a blocker here):** the T31 `uq_supplier_name` index is
a GLOBAL unique constraint on `supplier.name` — so even after
stamping, two different buyers cannot create a supplier called
`Meridian`. That is an existing schema trade-off, not an issue for
this backfill.

---

## Documents — `organization_id` (owner org at upload time)

Task rule #7: the document owner org MAY be derived from its parent
project. Since every project above is NEEDS CONFIRMATION, every
document's owner org is also NEEDS CONFIRMATION — it inherits the
parent's eventual mapping.

| # | document_id | parent project | type | filename | classification | plausible owner |
|---|---|---|---|---|---|---|
| 1 | `c9f1edeb-ccea-4da8-894f-ffe83dca63eb` | `xyz` | boq | `boq.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 2 | `a140253d-34db-4a61-8537-e2a9452b393e` | `xyz` | quotation | `quotation_meridian.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 3 | `6a699de0-7f59-4b09-9161-fb5dcd435d5a` | `xyz` | quotation | `quotation_northstar.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 4 | `ea2c12e1-5052-4ad0-905f-e03cae1f8ec0` | `xyz` | quotation | `quotation_volteq.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 5 | `9447ee0a-2688-4279-8d24-e4b183946da1` | `xyz` | datasheet | `datasheet_capacitor_bank_100kvar_meridian.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 6 | `e1f14aa9-89fb-4625-9142-4e7397594d19` | `xyz` | datasheet | `datasheet_led_highbay_150w_meridian.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 7 | `3162cce1-c211-441c-9ba2-d9062f64d5c5` | `xyz` | datasheet | `datasheet_mccb_100a_4p_volteq.pdf` | NEEDS CONFIRMATION | `test1` (via `xyz`) |
| 8 | `91b9bf99-57ae-4cf3-b829-e8ad39a362c2` | `reviewer-identity-probe` | quotation | `quotation_meridian.pdf` | NEEDS CONFIRMATION | `test1` |
| 9 | `e9979670-7956-442c-b0da-88126a2e62c6` | `reviewer-identity-probe` | datasheet | `datasheet_mccb_100a_4p_volteq.pdf` | NEEDS CONFIRMATION | `test1` |
| 10 | `3d80a288-b948-464a-a888-692e42b9ceae` | `iit` | boq | `BOQ_964851(2).pdf` | NEEDS CONFIRMATION | `test1` |
| 11 | `895d7427-8f12-4047-8fd0-5980bd7afcf4` | `iit` | boq | `BOQ_964851.xls` | NEEDS CONFIRMATION | `test1` |
| 12 | `41258891-798b-44fd-8856-dbbbdb43c0d2` | `Golden XLS Browser Probe` | boq | `BOQ_964851.xls` | NEEDS CONFIRMATION | `test1` |
| 13 | `67d44e93-9316-4095-a1e5-6815e21bce94` | `Golden XLS Browser Probe` | boq | `BOQ_golden_probe.csv` | NEEDS CONFIRMATION | `test1` |
| 14 | `66cdfb5f-ce87-459d-9916-02d231266f7f` | `test new` | boq | `ProcureAI_sample_BOQ.docx` | NEEDS CONFIRMATION | `test1` |
| 15 | `4d4bf01a-d9e7-40f4-911e-50770b16c8d1` | `test 2` | boq | `ProcureAI_sample_BOQ.docx` | NEEDS CONFIRMATION | `test1` |
| 16 | `4142b32c-b86b-4820-8bd0-7d747123e323` | `test 2` | quotation | `sample_supplier_quote.pdf` | NEEDS CONFIRMATION | `test1` |
| 17 | `e4f2da57-41f4-4367-bfe4-5c439f0af799` | `test 2` | quotation | `sample_supplier_quote_test2_aligned.pdf` | NEEDS CONFIRMATION | `test1` |

Once the parent project's owner is confirmed, each document inherits
it directly — a mechanical copy, not a business decision.

---

## Documents — `uploader_organization_id` (who physically uploaded)

Task rule #8 requires independent, verified provenance. The pre-T31
schema has **none** of the following columns anywhere: `uploaded_by`,
`uploader_user_id`, `uploader_org_id`, `created_by`, `session_id`.
Filename and `type` are explicitly forbidden as uploader signals, and
`document.extracted` only carries parser metadata (`extractor` version,
`extracted_at`, parse warnings) — not the uploader.

| document_id | classification | notes |
|---|---|---|
| **All 17** | **UNKNOWN** | No column in the legacy schema identifies the uploader; no session / audit log exists; filename-based inference is explicitly forbidden. |

**Business-owner decision required for all 17 cells.** Two possible
policies the operator can state in writing:

1. **"Same as owner org."** For a buyer self-upload that is the only
   one physically possible under single-tenant pre-T31 operation; the
   operator can set `uploader_organization_id = organization_id` for
   every row. That is still a *business statement*, not an evidence
   claim — hence the UNKNOWN label — but it is the simplest safe
   default.
2. **"Different uploader org."** Only meaningful once supplier orgs
   exist AND the operator has an out-of-band record (email thread,
   portal log, chat transcript) that says a supplier user uploaded
   the quotation. None of that is in the DB. If the policy needs
   this, those supplier orgs must first be created in the
   `organization` table.

---

## Counts summary

| Column | rows total | VERIFIED | NEEDS CONFIRMATION | UNKNOWN |
|---|---:|---:|---:|---:|
| `project.organization_id` | 6 | 0 | 6 | 0 |
| `supplier.organization_id` | 4 | 0 | 4 | 0 |
| `document.organization_id` | 17 | 0 | 17 | 0 |
| `document.uploader_organization_id` | 17 | 0 | 0 | 17 |

**No mappings are VERIFIED** — therefore no proposed CSV copies with
pre-filled organization_id cells have been produced. The original
exported templates in `t31_backfill_templates_migration_test/` are
preserved unchanged.

---

## Unresolved questions for the business owner

1. Is `test1` the correct owner for **all 6** legacy projects, or does
   any of them belong to a buyer that does not yet exist in this
   database? If the latter, create that buyer in `organization` first.
2. Same question for **all 4** suppliers under the A8 rule.
3. For the 17 documents, is the uploader policy "same as owner org"
   or "distinct supplier-org uploader"? If the latter, which
   documents, and under which (not-yet-existing) supplier orgs?
4. Any legacy project that should be **archived** rather than mapped
   (so it never participates in future tenant queries)? The schema
   has no such archive flag today — keep the question on record.
