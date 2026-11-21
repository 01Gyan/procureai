"""FastAPI application entry point for ProcureAI 2.0.

This is a minimal skeleton: it exposes a single health-check endpoint and wires in
configuration. It contains **no business logic** yet — no document ingestion, matching,
anomaly detection, compliance checks or database access.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .api import documents as documents_api
from .api import projects as projects_api
from .api import suppliers as suppliers_api
from .config import get_settings
from .db.session import get_engine

app = FastAPI(
    title="ProcureAI 2.0 API",
    version="0.0.0",
    description=(
        "Evidence-driven procurement decision-support API (skeleton). "
        "Decision-support only: a human reviews and approves all decisions."
    ),
)

# CORS — allow the Vite dev server. Production origins get added here when the
# deployment target is chosen (see docs/ROADMAP.md 30 Nov security review).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class HealthResponse(BaseModel):
    """Response model for the health-check endpoint."""

    status: str
    app_env: str


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    """Liveness/readiness check.

    Returns a simple status so clients and deployment tooling can verify the service is up.
    """

    settings = get_settings()
    return HealthResponse(status="ok", app_env=settings.app_env)


class DatabaseHealthResponse(BaseModel):
    """Response model for the database health-check endpoint."""

    status: str
    database: str


@app.get("/health/db", response_model=DatabaseHealthResponse, tags=["system"])
def health_db() -> DatabaseHealthResponse:
    """Database connectivity check.

    Opens a short-lived connection, runs ``SELECT current_database()`` and returns
    the database name. Never logs or returns the connection string or password.
    Returns HTTP 503 with a safe reason code if the database is unreachable.
    """
    try:
        with get_engine().connect() as conn:
            dbname = conn.execute(text("SELECT current_database()")).scalar_one()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "unreachable", "reason": exc.__class__.__name__},
        )
    return DatabaseHealthResponse(status="ok", database=str(dbname))


# --- Routers ---
app.include_router(projects_api.router)
app.include_router(suppliers_api.router)
app.include_router(documents_api.router)
