# Medical Equipment Procurement FY 2024-25 — attribute-seed files

Two JSON files the Attribute-Seed step consumes:

- `source/boq_attributes.json` — **buyer-required** technical attributes per BOQ line, and which of them are mandatory (hard eligibility gates).
- `source/datasheets.json` — technical attributes the **supplier actually stated** per (BOQ line, supplier) pair.

Upload both from the project page's "Attribute seed" panel. After seeding, running SpecCheck compares each `datasheets.json` row against the matching `boq_attributes.json` row for its BOQ line and writes `compliant` / `non_compliant` / `unknown` per attribute.

---

## Two sources, kept separate

| | Buyer-required (`boq_attributes.json`) | Supplier-stated (`datasheets.json`) |
|---|---|---|
| **Source of truth** | The buyer's purchase requisition / tender technical specification. Never the supplier's quotation. | The supplier's quotation text + any datasheet attached. |
| **Who declares it** | The buyer / procurement officer. | The supplier. |
| **If value is missing** | Leave the entry's `attributes` block empty. SpecCheck emits `no_requirements_for_boq_line:<n>`, which the UI surfaces. | Omit the attribute from the entry. SpecCheck records it as `unknown` (never silently `compliant`). |

Mixing the two — e.g. inferring a buyer requirement from what a supplier wrote in their quotation description — breaks the honesty-and-evidence rule in `CLAUDE.md`. These files are deliberately kept apart on that basis.

---

## What is populated in these files

### Buyer requirements (`boq_attributes.json`)

**Nothing.** All three BOQ entries have an empty `attributes` block. No buyer-requirement document was provided when these files were prepared, so there is no authoritative source for required values. The entries are present only so the seeder validates (one entry per DB BOQ line_no); SpecCheck will correctly emit `no_requirements_for_boq_line:1`, `:2`, `:3` and write zero `ComplianceCheck` rows until the buyer fills these in.

### Supplier-stated values (`datasheets.json`)

| BOQ line | What the supplier's quotation showed | Seeded? |
|---|---|---|
| 1 | Description "Bon drills set - Large" | `size: Large` |
| 2 | Description "Bon drills set - Small" | `size: Small` |
| 3 | **Unpriced row**; no clear size evidence in the quotation | `attributes: {}` (nothing stated = nothing seeded) |

The supplier letterhead reads *Demo Supplier Ltd.*; the project links this quotation to supplier record **S1**. The `supplier` field in each entry uses `"S1"` — the registry identifier. (Note: the seeder matches by `quotation_ref` + `quote_line_no` only; the `supplier` field is a label, not a key.)

---

## What is deliberately NOT populated (missing evidence)

For a Bon drills set a buyer would typically require some subset of:

- `chuck_size_mm` — drill chuck diameter
- `max_rpm` — maximum spindle speed
- `max_torque_nm` — maximum torque
- `voltage_v` + `battery_ah` (if cordless) **or** `voltage_v` + `current_a` (if corded)
- `warranty_months` — manufacturer warranty
- `country_of_origin` / `manufacturer` if the buyer restricts suppliers
- Medical / dental certifications: `iso_13485`, `ce_marking`, `cdsco_registration`, …

None of these appear in the supplier's quotation or in a buyer requisition supplied to this project. **Do not add them here unless you have a document to cite.** Fabricated specs produce fabricated compliance results.

When the buyer's tender specification and the supplier's datasheet arrive:

1. For each BOQ line in `boq_attributes.json`, list the required attribute values and mark the mandatory ones.
2. For each (BOQ line, supplier) pair in `datasheets.json`, copy the supplier-stated values from their datasheet. Omit any value the supplier did not state.
3. Re-run the JSON-shape test (`pytest tests/test_attribute_seed_medical_equipment.py`) so a typo doesn't make the datasheet prefix match nothing.
4. Upload both files via the "Attribute seed" panel → **Seed attributes**.

---

## Assumptions to verify before uploading

- **`QuoteItem.quotation_ref` in the DB** — the datasheet entries assume the parser stored `TEST-QUO-2026-001`. If this project was uploaded before the quotation-parser fix landed, the stored value may be `NULL` (which makes the prefix match drop silently). Confirm what's in the DB first, and update the `quotation_ref` prefix in `datasheets.json` to match if needed.
- **Supplier identifier** — the file uses `"S1"` because the buyer manually linked this quotation to supplier S1. If a different supplier record is intended, change the `supplier` label (this is cosmetic — matching is unaffected).

---

## Backend contract this follows

- `backend/app/services/attribute_seed.py` is the only writer of `BoqItem.attributes` and `QuoteItem.attributes`.
- `_validate_boq_mapping` requires exactly one entry per DB BOQ `line_no`; duplicates or missing entries abort the seed without writing. An **empty `attributes` block is accepted** — it is the honest "no requirement declared yet" state.
- `seed_quote_attributes_from_file` matches a `datasheets.json` entry to a `QuoteItem` when `file_ref.startswith(row.quotation_ref)` AND `quote_line_no == row.line_no`.
- `BoqItem.attributes` / `QuoteItem.attributes` envelope is `{"attributes": {...}, "mandatory": [...]}` — quote-side's `mandatory` is always `[]`.

---

## Nothing is seeded into the database by these files

Creating or editing these files does not run the seeder. To apply them, upload both from the project page UI and click **Seed attributes**. Existing records (BOQ items, quotations, confirmed matches, compliance_check rows, reviewer overrides) are preserved by the seeder — only `BoqItem.attributes` and `QuoteItem.attributes` are written.
