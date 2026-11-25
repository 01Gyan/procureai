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

🟡 **Project setup — foundation stage (backend + frontend + database).**

This repository contains the project scaffolding, documentation, a **minimal FastAPI backend
skeleton** (`GET /health`, Pydantic settings), a **React + TypeScript + Vite + Tailwind v4
frontend scaffold** (dashboard shell, dark-mode toggle, live backend-health indicator), and
a **PostgreSQL 18 database** (`procureai`) wired in via **SQLAlchemy 2 + psycopg 3 + Alembic**
with the first migration (`project`, `supplier`, `document` tables) ready to apply. Frontend
pages beyond the dashboard shell are stubs that render "Not implemented yet" rather than
fabricated data.

Dependency installation status: backend deps are installed in `backend/.venv/` **except for
the three new database packages** (SQLAlchemy, Alembic, psycopg) added to
`backend/requirements.txt` this turn — run `pip install -r backend/requirements.txt` to
pick them up. Frontend deps are not installed yet (`npm install` inside `frontend/`).

There are still **no application features** — no document ingestion, matching, anomaly
detection, compliance checks, API endpoints that read/write the DB, or ML models. The
database schema exists but no row has been written yet. Everything described under "Planned
features" below is **planned, not implemented**.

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
├── frontend/                 # React + TS + Vite + Tailwind v4 scaffold (dashboard shell only)
├── backend/                  # FastAPI skeleton: app/ (main, config), tests/, requirements.txt
├── .vscode/tasks.json        # Ctrl+Shift+B → start backend + frontend dev servers in parallel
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

- **Frontend** — scaffold exists at [frontend/](frontend/README.md); run `npm install` inside
  `frontend/` and then `npm run dev` (or use the VS Code compound task below). Dependencies
  are **not** installed yet.
- **Backend** — skeleton exists; see [backend/README.md](backend/README.md) for how to create a
  virtual environment, install dependencies and run the dev server. Backend deps are already
  installed in `backend/.venv/`.
- **VS Code compound task** — press **Ctrl+Shift+B** to start the backend (uvicorn) and
  frontend (vite) dev servers in parallel, each in its own labelled terminal panel.
- **Database** — (planned) PostgreSQL / Supabase. _Connection and migrations TBD._
- **Environment variables** — copy `.env.example` to `.env` and fill in values once services
  exist. Never commit `.env`.

### Document storage

V1 writes uploaded PDFs to a local directory, resolved in this order:

1. Environment variable **`STORAGE_ROOT`** (absolute path). Use this to point at a
   mounted persistent disk in production.
2. Otherwise the baked-in default `backend/storage/` (git-ignored).

**Known V1 limitation — ephemeral storage.** On Render Free (the V1 deploy target)
the container filesystem is wiped on every cold start and redeploy. `Document` rows
and all derived data (BOQ/quote items, matches, SpecCheck, reviews) remain in
PostgreSQL, but the raw PDF bytes may be gone. The content, extract and parse
endpoints therefore return **HTTP 410 `file_missing_after_restart`** when the stored
file is absent, and the UI prompts the user to re-upload the document. This is
honest-by-design — ProcureAI never silently reseeds synthetic files over real
uploads. Object storage is planned for a post-V1 release.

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

- [docs/ROADMAP.md](docs/ROADMAP.md) — fixed deadlines (30 Nov / 5 Dec 2026), day-by-day
  schedule, and verified-vs-planned status.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — planned architecture (decisions marked
  unimplemented).
- [docs/DATABASE.md](docs/DATABASE.md) — data model (core 3 tables implemented; 6 still
  proposed).
- [docs/API.md](docs/API.md) — proposed API areas (not implemented).
- [docs/TESTING.md](docs/TESTING.md) — testing strategy and commands.
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) — current status and next task.
- [CLAUDE.md](CLAUDE.md) — permanent working instructions.
