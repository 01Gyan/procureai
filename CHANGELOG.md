# Changelog

All notable changes to ProcureAI 2.0 are recorded here.

The format is loosely based on [Keep a Changelog](https://keepachangelog.com/).
This project has not yet reached a versioned release; entries are grouped under **Unreleased**.

## [Unreleased]

### Added
- **Git repository initialized** (`git init`).
- **Backend FastAPI skeleton.** Added `backend/app/` with `main.py` (FastAPI app and an
  implemented `GET /health` endpoint), `config.py` (Pydantic settings from the environment),
  a `/health` test (`backend/tests/test_health.py`), `requirements.txt`, `pyproject.toml`
  (pytest config) and `backend/README.md`. No business logic.
- **Backend verified.** Created `backend/.venv/`, installed dependencies, ran `pytest`
  (1 passed), and confirmed `GET /health` returns `{"status":"ok","app_env":"development"}`
  with `/docs` reachable on the dev server.
- **Project setup has begun.** Created the initial repository foundation:
  - Folder structure for `frontend/`, `backend/`, `ml/` (matching, anomaly_detection,
    evaluation), `tests/`, `docs/` and `.claude/` (rules, skills, agents).
  - Documentation: `README.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/API.md`,
    `docs/TESTING.md`, `docs/DEVELOPMENT_LOG.md`.
  - `CLAUDE.md` with permanent working instructions.
  - `.gitignore` and `.env.example` template.

_No application code, database connection or ML model exists yet. All features remain planned._
