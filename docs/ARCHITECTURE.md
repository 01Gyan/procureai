# Architecture (Planned)

> **Status: proposed.** This document describes the *intended* architecture of ProcureAI 2.0.
> Nothing here is implemented yet. Items are explicitly marked **[NOT IMPLEMENTED]** so no one
> mistakes a plan for a working component.

---

## 1. Overview

ProcureAI 2.0 is planned as a three-tier system — a React frontend, a FastAPI backend, and a
set of ML helpers — over a PostgreSQL database. The guiding principle is **evidence-driven
decision support**: the backend assembles comparisons and signals, always carrying a reference
back to the source document, and a human reviews and approves the final decision.

```
┌────────────┐      HTTP/JSON       ┌─────────────┐      calls      ┌──────────────┐
│  Frontend  │ ───────────────────▶ │   Backend    │ ─────────────▶ │  ML helpers  │
│ React/Vite │ ◀─────────────────── │   FastAPI    │ ◀───────────── │ scikit-learn │
└────────────┘                      └─────────────┘                 └──────────────┘
                                          │
                                          │ SQL
                                          ▼
                                   ┌─────────────┐
                                   │ PostgreSQL  │
                                   │ (Supabase?) │
                                   └─────────────┘
```

All boxes above are **[NOT IMPLEMENTED]**.

---

## 2. Frontend — [PARTIALLY IMPLEMENTED: dashboard shell only]

- **Stack:** React 19 + TypeScript, built with Vite 6, styled with **Tailwind CSS v4**
  (`@tailwindcss/vite` plugin, no PostCSS), hand-written shadcn/ui-style primitives (`Button`,
  `Card`) with `components.json` ready for future `npx shadcn@latest add …` calls. Routing with
  **React Router v7**; data fetching via **TanStack Query v5**; icons from **lucide-react**.
- **Implemented today:** app shell (sidebar + topbar + content outlet); dashboard page with
  real empty-state metric tiles and a live backend-health chip calling `GET /health`; dark-mode
  toggle persisted in `localStorage`; Vitest tests for `EmptyState` and `MetricCard`.
- **Responsibilities (planned):** document upload, offer-comparison views, surfacing
  flags/risks with their evidence, and the human review/approval workflow — all currently
  stubbed as "Not implemented yet" pages.
- **Principle:** the UI must always show *why* — every flag or recommendation links to the
  source evidence. The UI never presents an automatic approval; `MetricCard` renders "—" +
  "No data yet" instead of a fabricated number.

## 3. Backend (planned) — [NOT IMPLEMENTED]

- **Stack:** Python, FastAPI, Pydantic for request/response models and validation.
- **Responsibilities:**
  - Document ingestion and parsing (BOQ, RFQ, quotations, datasheets).
  - Normalizing line items and persisting structured data.
  - Orchestrating ML helpers (matching, anomaly detection) and compliance checks.
  - Assembling comparisons and evidence trails for the frontend.
  - Enforcing the human-review gate — no endpoint auto-approves a supplier.
- **Data processing libraries (planned):** pandas, openpyxl (Excel), PyMuPDF or pdfplumber
  (PDF).

## 4. ML helpers (planned) — [NOT IMPLEMENTED]

Kept deliberately simple, cautious and explainable. Located under `ml/`.

- **`ml/matching/`** — suggest likely matches between BOQ items and supplier quote lines using
  **TF-IDF vectorization + cosine similarity**. Output is a *suggestion with a score* for human
  confirmation, not an automatic mapping.
- **`ml/anomaly_detection/`** — flag possible price anomalies using **Isolation Forest**. Flags
  are cautious prompts for review, never conclusions. Thresholds favor false positives over
  missed review.
- **`ml/evaluation/`** — metrics and evaluation utilities to measure matching/anomaly quality
  on labeled examples before any model is relied upon.

## 5. Database (planned) — [NOT IMPLEMENTED]

- **Engine:** PostgreSQL. **Supabase** is the likely managed host.
- **Role:** store projects, uploaded documents, parsed line items, supplier quotes, match
  decisions, flags and review/approval records — each with references back to source documents.
- Proposed entities and relationships are described in [DATABASE.md](DATABASE.md).

---

## 6. Cross-cutting concerns (planned)

- **Evidence traceability** — every derived value carries a reference to its source document
  and location. This is a hard requirement, not an add-on.
- **Unknown ≠ compliant** — absence of evidence is recorded as *unknown*; the system never
  infers compliance from silence.
- **Human-in-the-loop** — approval is a deliberate human action captured in the data model.
- **Secrets** — all configuration via environment variables; no secrets in source; `.env`
  files are never committed.

---

## 7. Open decisions (not yet decided)

- PDF parsing library: **PyMuPDF vs pdfplumber** — to be chosen against real datasheets.
- Hosting/managed DB: **Supabase** assumed but not committed.
- Auth model and multi-tenant boundaries — not yet designed.
- How evidence snippets are stored (extracted text vs. page/coordinate references) — TBD.
