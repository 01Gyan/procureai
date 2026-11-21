# Electrical procurement — synthetic dataset v1

**All data in this folder is SYNTHETIC. It does not describe any real project,
supplier, product, quotation or market price. Numbers are illustrative only.**

Used for development and evaluation of ProcureAI 2.0's ingestion, matching,
anomaly-detection and compliance-check modules.

## Layout

```
electrical-v1/
├── README.md                          ← this file
├── source/                            ← the "raw" procurement documents
│   ├── project.json                   ← one fictional project, 15-line BOQ context
│   ├── boq.csv                        ← 15 BOQ lines (requirement side)
│   ├── quotation_volteq.csv           ← Volteq Switchgear Pvt. Ltd. (SYNTHETIC)
│   ├── quotation_northstar.csv        ← Northstar Electricals LLC  (SYNTHETIC)
│   ├── quotation_meridian.csv         ← Meridian Power Systems     (SYNTHETIC)
│   ├── datasheets.json                ← per-supplier technical attributes per item
│   └── pdf/                           ← PDF versions of the above, for extractor testing
│       ├── quotation_volteq.pdf
│       ├── quotation_northstar.pdf
│       ├── quotation_meridian.pdf
│       ├── datasheet_mccb_100a_4p_volteq.pdf
│       ├── datasheet_led_highbay_150w_meridian.pdf  (IP rating deliberately absent)
│       └── datasheet_capacitor_bank_100kvar_meridian.pdf  (reactor deviation note)
└── evaluation/                        ← expected results — NEVER used as training input
    └── matching_labels.json           ← labelled positive / negative BOQ ↔ quote pairs
```

The `source/` files are the inputs to the system — the kind of thing a real
procurement team would feed ProcureAI. The `evaluation/` files are the
expected answers, kept separate so matching / anomaly models cannot
accidentally train against their own evaluation set.

## The project

- **Code:** `PROJ-SYN-001`
- **Name:** *Block B Industrial Fit-out — LT switchgear & cabling (SYNTHETIC)*
- **Currency:** INR
- **Suppliers invited:** 3

## The BOQ

15 lines covering a representative LT electrical scope — MCCBs, ACB, contactor,
distribution board, XLPE power cables, control cable, cable tray, earthing
strip, LED lighting, emergency light, capacitor bank, power analyser,
push-button station. Each line carries a `source_ref` back to the BOQ document.

## Deliberate test cases (why this dataset is interesting)

| Case | Where to look | Expected system behaviour |
|---|---|---|
| **Equivalent items described differently** | BOQ-001 vs Volteq L1 vs Northstar L1 vs Meridian L1 (all MCCB 100A 4P 36kA with three different wordings) | Matching should link all three to BOQ-001 as *positive*. |
| **Similar wording but technically different** | BOQ-002 (MCCB 250A **4P**) vs Volteq L2 (MCCB 250A **3P**) | Matching may *suggest* this pair; SpecCheck must flag the pole-count mismatch as **non_compliant** (hard gate). |
| **Unit mismatch** | BOQ-006 (`500 metre`) vs Northstar L6 (`1 coil` of 500 m) | Normaliser must bring both to the same unit before comparing. |
| **Quantity mismatch** | BOQ-009 (`240 m`) vs Meridian L9 (`200 m`) | Partial coverage — flag as *under-quoted*. |
| **Missing technical spec** | Meridian L11 (LED high-bay) — no `ip_rating` in `datasheets.json` | SpecCheck must record `unknown` (never silently `compliant`). |
| **Missing commercial information** | Northstar does not quote BOQ-015 (push-button station); Meridian does not quote BOQ-004 (ACB) | Comparison must show a gap rather than a zero price. |
| **Unusually HIGH price** | Volteq L6 cable at ₹450/m vs ~₹230/m elsewhere | Anomaly detection should flag Volteq L6 (score > threshold, `reason="high outlier vs peer quotes"`). |
| **Unusually LOW price** | Meridian L13 capacitor bank at ₹215 000 vs ₹480 000 – 520 000 elsewhere | Anomaly detection should flag Meridian L13 as low outlier. |
| **Delivery differences** | Volteq 3–10 wk; Northstar 5–12 wk; Meridian 8–14 wk | Comparison should surface lead-time trade-off, not reduce to a single "winner". |
| **Warranty differences** | Volteq 24 m, Northstar 12 m, Meridian 36 m *but* excludes LED driver | DecisionTrace must present the exclusion alongside the longer warranty. |
| **Scope exclusion** | Volteq cables: *"Glands, lugs, laying excluded"*; Meridian: *"Installation at site not included"*; Northstar: *"Testing & commissioning excluded"* | RiskGraph must list the exclusion against the supplier. |
| **Compliance gap** | BOQ-015 requires IP65; Meridian L15 offers IP54 | SpecCheck → `non_compliant`. |

## Internal consistency

- Every quotation row has a `source_ref` that mirrors a real quotation line reference.
- Every BOQ row has a `source_ref` that mirrors a real BOQ line reference.
- `datasheets.json` entries are keyed by `boq_line_no` + `supplier` so a parser can join them back.
- `matching_labels.json` references `boq_line_no` + `supplier` + `quote_line_no` so it stays
  valid even if a quotation is re-ordered or a column is renamed.

## What this dataset is NOT

- Not real market prices.
- Not representative of any real supplier's catalogue.
- Not safe to use for financial modelling or benchmarking.
- Not yet loaded into PostgreSQL (database insertion is a separate task).

## Licence / use

Internal to ProcureAI 2.0 development. The content is wholly fabricated; the
brand and product names ("Volteq", "Northstar", "Meridian", "Block B", etc.)
are inventions and do not refer to any real entity.
