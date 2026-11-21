# Database

> **Status: core schema implemented (3 of 9 tables); the rest are still proposed.**
>
> - ✅ **Implemented:** `project`, `supplier`, `document` (initial Alembic migration
>   `20261121_0001_initial_schema`).
> - ⏳ **Still proposed, not yet implemented:** `boq_item`, `quote_item`, `item_match`,
>   `anomaly_flag`, `compliance_check`, `review`. Each will land in its own migration
>   alongside the feature that needs it.
>
> Live engine: **PostgreSQL 18.4** on localhost, database `procureai`. Credentials live in
> `backend/.env` only — never in source.

---

## Engine

- **PostgreSQL 18.4** (local install on the developer machine).
- Access via **SQLAlchemy 2.x** ORM + **psycopg 3** driver.
- Migrations via **Alembic** (`backend/alembic/`).
- Connection string format: `postgresql+psycopg://user:password@host:port/dbname`, read from
  `DATABASE_URL` in `backend/.env`.
- Supabase as the eventual managed host is still on the table but **not committed**.

## Design goals

- Every derived fact (a match, a flag, a compliance result) must be traceable to the **source
  document** it came from.
- **Missing evidence is stored as `unknown`**, never silently as compliant/passing.
- **Human review and approval** are first-class records — the schema must capture who approved
  what, and when.

---

## Entities

> ✅ = implemented in the initial migration. ⏳ = still proposed.

### ✅ `project`
A procurement exercise (e.g. one electrical tender).
- `id`, `name`, `description`, `status`, `created_at`.

### ✅ `document`
An uploaded file and its type.
- `id`, `project_id` → `project`, `type` (`boq` | `rfq` | `quotation` | `datasheet`),
  `filename`, `storage_ref`, `uploaded_at`, `parse_status`.

### ✅ `supplier`
A supplier/vendor.
- `id`, `name`, `contact`, `created_at`.

### ⏳ `boq_item`
A line item from a BOQ/RFQ (the requirement side).
- `id`, `project_id` → `project`, `source_document_id` → `document`, `line_no`, `description`,
  `quantity`, `unit`, `spec_attributes` (JSON), `source_ref` (page/row evidence).

### ⏳ `quote_item`
A priced line from a supplier quotation (the offer side).
- `id`, `project_id` → `project`, `supplier_id` → `supplier`,
  `source_document_id` → `document`, `line_no`, `description`, `quantity`, `unit`, `unit_price`,
  `currency`, `lead_time`, `spec_attributes` (JSON), `source_ref`.

### ⏳ `item_match`
A suggested or confirmed link between a `boq_item` and a `quote_item`.
- `id`, `boq_item_id` → `boq_item`, `quote_item_id` → `quote_item`, `similarity_score`,
  `status` (`suggested` | `confirmed` | `rejected`), `confirmed_by`, `confirmed_at`.

### ⏳ `anomaly_flag`
A cautious price-anomaly signal for review.
- `id`, `quote_item_id` → `quote_item`, `score`, `reason`, `status`
  (`open` | `reviewed_ok` | `reviewed_issue`), `reviewed_by`, `reviewed_at`.

### ⏳ `compliance_check`
A technical-compliance comparison against a requirement/datasheet value.
- `id`, `quote_item_id` → `quote_item`, `attribute`, `required_value`, `quoted_value`,
  `result` (`compliant` | `non_compliant` | `unknown`), `evidence_ref`.

### ⏳ `review`
A human review/approval decision (the human-in-the-loop record).
- `id`, `project_id` → `project`, `subject_type`, `subject_id`, `decision`
  (`approved` | `rejected` | `needs_more_info`), `reviewer`, `notes`, `decided_at`.

---

## Proposed relationships (text ERD)

```
project 1───* document
project 1───* boq_item
project 1───* quote_item
supplier 1───* quote_item
boq_item 1───* item_match *───1 quote_item
quote_item 1───* anomaly_flag
quote_item 1───* compliance_check
project 1───* review
```

---

## Not yet decided

- Storage of evidence snippets: extracted text vs. page/coordinate references.
- How `spec_attributes` are normalized across heterogeneous datasheets.
- Multi-tenancy / access boundaries.
- Migration tooling (e.g. Alembic vs. Supabase migrations).
