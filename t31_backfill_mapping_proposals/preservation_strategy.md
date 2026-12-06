# T31 — Legacy Preservation Strategy (no schema change)

**Business decisions encoded:**
- Preserve all 6 legacy projects; do NOT assign them to `test1`.
- Assign the 4 suppliers to buyer `test1`.
- For the 17 documents, `uploader_organization_id = organization_id`.

**The constraint that drives the strategy:** migration `20261204_0010`
will enforce NOT NULL on every `organization_id` column. No legacy row
can keep NULL. The only way to preserve legacy projects **without**
putting them under a buyer tenant is to point them at an existing
non-buyer organisation.

## Strategy: Platform organisation as legacy holding pen

Use the already-existing **Platform** organisation
(`0627ef57-2d66-4e76-978c-17de60aba87d`, kind=`platform`, status=`active`)
as the owner of all 6 projects and the owner + uploader of all 17
documents. `test1` (`5e9ef50e-b157-4670-a2e1-bd593aeba745`) owns the 4
suppliers.

Why this is safe **without any schema change, new migration, new
organisation row, or application-code change**:

1. **Tenant isolation is already enforced by `require_v2_tenant_scope`.**
   Every business router filters by the authenticated tenant's
   `organization_id` (`backend/app/security/tenant_auth.py`). A `test1`
   procurement officer carries `organization_id = test1_uuid`; the
   query `WHERE organization_id = test1_uuid` never matches a
   Platform-owned row. There is no new filter or code path to write.
2. **Platform roles are rejected on business routes by default.**
   `allow_platform=False` in every `require_v2_tenant_scope(...)` call
   on `read_v2.py` / `write_v2.py`. A platform-admin user cannot
   `GET /projects` or `GET /documents` either — the legacy rows are
   invisible to **every** user role via the live API surface.
3. **Referential integrity is intact.** All four FKs
   (`project.organization_id`, `supplier.organization_id`,
   `document.organization_id`, `document.uploader_organization_id`)
   point at `organization(id)` ON DELETE RESTRICT. The Platform org
   already exists, so every FK edge resolves.
4. **Migration `20261204_0010` will pass.** After the backfill,
   every `organization_id` column is non-NULL — the zero-NULL guard
   succeeds, the four `ALTER COLUMN NOT NULL` statements land.
5. **Suppliers live under `test1` per A8 (buyer-owned vendor-master).**
   Supplier names (`Meridian`, `Northstar`, `Volteq`,
   `Demo Electrical Supplies`) remain globally unique per
   `uq_supplier_name`.

## What this strategy explicitly does NOT do

- No new `organization` row is created. The Platform org from the
  existing seed is reused.
- No new `kind` value — we rely on the existing CHECK
  `kind IN ('platform', 'buyer', 'supplier')`.
- No new table, no new column, no new index.
- No new application code. No new query. No new filter.
- No change to `backfill_organization_ids.py`,
  `export_backfill_templates.py`, `seed_platform_admin.py`, or any
  migration.

## Files proposed in this directory (data only; nothing applied)

| File | Rows | Semantics |
|---|---|---|
| `projects.csv` | 6 | All six legacy projects → Platform org |
| `suppliers.csv` | 4 | All four suppliers → `test1` |
| `documents.csv` | 17 | Both org columns → Platform org (uploader = owner, per approved default) |

The exported templates in `t31_backfill_templates_migration_test/` are
NOT modified — these are proposed copies the operator reviews first.

## What the operator does when ready (NOT performed this turn)

Per rule #5 (no backfill / seed / migrate this turn) the next
operator-driven steps are:

1. Copy these three CSVs into `t31_backfill_templates_migration_test/`
   (replacing the empty templates) or run the backfill with
   `--projects-csv t31_backfill_mapping_proposals/projects.csv` etc.
2. Dry-run against `procureai_t31_migration_test`:
   ```
   DATABASE_URL=postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_migration_test \
   python -m scripts.backfill_organization_ids \
     --confirm-target-db \
     --expected-database procureai_t31_migration_test \
     --expected-host 127.0.0.1 --expected-port 5544 \
     --projects-csv  t31_backfill_mapping_proposals/projects.csv \
     --suppliers-csv t31_backfill_mapping_proposals/suppliers.csv \
     --documents-csv t31_backfill_mapping_proposals/documents.csv \
     --report-json  t31_backfill_mapping_proposals/dry_run_report.json
   ```
3. Review the dry-run report: four `rows_updated` figures must be
   6 / 4 / 17 / 17; `missing_in_db`, `conflicts`,
   `unknown_organization_ids` all empty.
4. Re-run with `--apply` to commit.
5. `alembic upgrade 20261204_0010` — the zero-NULL guard now passes.

Every step above is operator-driven and gated by `--confirm-target-db`
plus the existing safety gates.

## Trade-offs and residual risk

- **Platform org as legacy owner mixes two meanings** (the operator
  tenant AND the legacy holding pen). A future admin route that lists
  "my Platform-owned projects" would accidentally surface legacy rows.
  Mitigation: any such route is a new design decision and will need an
  explicit filter.
- **MCP stdio read tools do not filter by organisation.** Whoever can
  run `python -m app.mcp` locally can read any project by id,
  including a Platform-owned legacy one. This is the same visibility
  stdio MCP has always had and is not new to this strategy.
- **If "legacy" semantics ever matter to the product** (say a
  Platform Admin UI needs to distinguish active-Platform rows from
  legacy rows), the recommended upgrade is a dedicated "legacy"
  buyer-kind organisation with `status='suspended'` and zero
  memberships. That is a one-row seed and remains within existing
  CHECK constraints — **no schema change**. We did not take that path
  this turn because rule #5 forbids seeding; the Platform-org path
  avoids the seed entirely.

## No schema change proposed

Everything above fits inside the current schema. No migration file is
required. If a future design wants a dedicated "legacy" kind value
(e.g. `kind='legacy'` on `organization`), that WOULD need a migration
to relax the `ck_organization_kind` CHECK — but that is not needed
and I have not written one.
