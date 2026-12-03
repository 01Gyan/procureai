# ProcureAI 2.0 — Backend

FastAPI + SQLAlchemy 2 + Alembic + PyMuPDF/openpyxl/python-docx + scikit-learn backend for ProcureAI 2.0.

Hosts the five procurement specialists (BidLevel, SpecCheck, RiskGraph, Price Anomaly, DecisionTrace) as REST endpoints under `app/api/` and as read-only MCP tools under `app/mcp/` (stdio entry point: `python -m app.mcp`).

**See the root [README.md](../README.md)** for project purpose, specialist capability matrix, tech stack, repository layout, local setup, environment variables, authentication, test commands, known limitations, and the documentation map. This file is a pointer; nothing here duplicates it.

## Quick reference

- Source layout: `app/api/` (routers) · `app/services/` (business logic) · `app/schemas/` (Pydantic + shared `Envelope v1.0`) · `app/models/` (ORM) · `app/mcp/server.py` (five MCP tools) · `app/db/` · `app/auth.py` · `app/storage.py` · `app/main.py` · `alembic/` · `tests/`.
- Configuration: `backend/.env` (template: [backend/.env.example](.env.example)). Never commit real secrets.
- Run commands (user-driven): `uvicorn app.main:app --reload`, `alembic upgrade head`, `.venv\Scripts\python.exe -m pytest -q`, `python -m app.mcp`.
