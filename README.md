# ProcureAI 2.0

**Evidence-driven procurement decision-support system.**

ProcureAI 2.0 helps procurement teams compare supplier offers and make better, defensible
purchasing decisions. It is **decision-support, not decision-making**: every recommendation is
backed by source evidence, and a human must review and approve the outcome. The system never
auto-approves a supplier.

The first demo focuses on **electrical procurement**. Users upload BOQs, RFQs, supplier
quotations and technical datasheets, and the system helps them compare offers, flag possible
price anomalies, check technical compliance, surface risks, and explain each recommendation
with traceable evidence.

---

## Status

🟡 **Project setup — foundation stage (backend skeleton working).**

This repository contains the project scaffolding, documentation, and a **minimal FastAPI backend
skeleton** with a single `GET /health` endpoint and environment-based configuration. Backend
dependencies are installed in `backend/.venv/`; `pytest` passes and the dev server returns
`{"status":"ok"}` on `/health`. There are still **no application features** — no document
ingestion, matching, anomaly detection, compliance checks, frontend screens, database
connection or ML models. Everything described under "Planned features" below is **planned,
not implemented**.

**Repository:** version-controlled with Git and hosted in a **private GitHub repository**.
Clone, read and push access is managed on GitHub; do not commit `.env` files or any secrets.

See [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) for the latest progress and the next
recommended task.

---

## Core principles

- **Evidence-first.** Every comparison, flag and recommendation points back to the source
  document it came from. Missing evidence is treated as *unknown*, never as *compliant*.
- **Human-in-the-loop.** The system assists and explains; a person reviews and approves.
  Suppliers are never approved automatically.
- **No invented data.** The system does not fabricate prices, compliance results, supplier
  details or evidence.
- **Cautious flagging.** Anomaly and compliance signals are presented as prompts for human
  review, not as verdicts.

---

## Planned features

> All items below are **planned**, not yet implemented.

- **Document ingestion** — upload and parse BOQs, RFQs, supplier quotations and technical
  datasheets (Excel and PDF).
- **Item matching** — suggest likely matches between BOQ line items and supplier quote lines
  using TF-IDF / cosine similarity, for human confirmation.
- **Offer comparison** — side-by-side comparison of supplier offers across price, lead time,
  technical attributes and completeness.
- **Price-anomaly flags** — cautious outlier detection (Isolation Forest) to prompt review of
  unusually high or low prices.
- **Technical compliance checks** — compare quoted specifications against datasheet/requirement
  values, marking gaps as unknown rather than compliant.
- **Risk surfacing** — highlight missing data, single-source items and other procurement risks.
- **Explainable recommendations** — every suggestion is accompanied by the evidence behind it.

---

## Planned technology stack

> Stack is **planned**; nothing below is installed or configured yet.

| Layer           | Planned tools                                                        |
| --------------- | ------------------------------------------------------------------- |
| Frontend        | React, TypeScript, Vite, Tailwind CSS, shadcn/ui                     |
| Backend         | Python, FastAPI, Pydantic                                           |
| Database        | PostgreSQL (Supabase as the likely managed service)                 |
| Data processing | pandas, openpyxl, PyMuPDF or pdfplumber                              |
| ML              | scikit-learn — TF-IDF / cosine similarity (matching), Isolation Forest (anomaly) |
| Testing         | Pytest, Vitest, Playwright                                           |

---

## Repository structure

The repository layout below works regardless of what you name the top-level folder — nothing in
the code or configuration depends on it being called `procureAI`.

```
<project-root>/
├── frontend/                 # React + TypeScript + Vite app (not yet created)
├── backend/                  # FastAPI skeleton: app/ (main, config), tests/, requirements.txt
├── ml/
│   ├── matching/             # Item-match suggestions (TF-IDF / cosine)
│   ├── anomaly_detection/    # Price-anomaly flags (Isolation Forest)
│   └── evaluation/           # ML evaluation utilities and metrics
├── tests/                    # Cross-cutting / integration tests
├── docs/                     # Project documentation (plans marked as proposed)
├── .claude/                  # Claude Code config (rules, skills, agents — empty for now)
├── CLAUDE.md                 # Permanent working instructions for Claude
├── CHANGELOG.md              # Notable project changes
├── .gitignore
└── .env.example              # Template for environment variables (no secrets)
```

Each component folder is currently a placeholder (kept via `.gitkeep`) and contains no
application code.

---

## Setup

> ⚠️ There is **nothing to run yet** — no dependencies, services or database are configured.
> The steps below describe the *intended* setup and will be filled in as each component is
> built.

- **Frontend** — (planned) Node.js + npm, Vite dev server. _Commands TBD._
- **Backend** — skeleton exists; see [backend/README.md](backend/README.md) for how to create a
  virtual environment, install dependencies and run the dev server. _(Nothing is installed yet.)_
- **Database** — (planned) PostgreSQL / Supabase. _Connection and migrations TBD._
- **Environment variables** — copy `.env.example` to `.env` and fill in values once services
  exist. Never commit `.env`.

See [docs/TESTING.md](docs/TESTING.md) for the planned vs. working test commands.

---

## Roadmap

1. **Foundation** (current) — repository structure, documentation, working conventions.
2. **Backend skeleton** — FastAPI app, health check, configuration loading.
3. **Document ingestion** — upload + parse BOQ / RFQ / quotation / datasheet files.
4. **Data model & database** — define and connect the PostgreSQL schema.
5. **Item matching** — TF-IDF / cosine suggestions with human confirmation.
6. **Offer comparison UI** — frontend screens for side-by-side comparison.
7. **Anomaly & compliance checks** — cautious flags with evidence.
8. **Explainability & review workflow** — evidence trails and human approval gates.

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — planned architecture (decisions marked
  unimplemented).
- [docs/DATABASE.md](docs/DATABASE.md) — proposed data model (not implemented).
- [docs/API.md](docs/API.md) — proposed API areas (not implemented).
- [docs/TESTING.md](docs/TESTING.md) — testing strategy and commands.
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) — current status and next task.
- [CLAUDE.md](CLAUDE.md) — permanent working instructions.
