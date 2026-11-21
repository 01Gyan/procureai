"""FastAPI application entry point for ProcureAI 2.0.

This is a minimal skeleton: it exposes a single health-check endpoint and wires in
configuration. It contains **no business logic** yet — no document ingestion, matching,
anomaly detection, compliance checks or database access.
"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from .config import get_settings

app = FastAPI(
    title="ProcureAI 2.0 API",
    version="0.0.0",
    description=(
        "Evidence-driven procurement decision-support API (skeleton). "
        "Decision-support only: a human reviews and approves all decisions."
    ),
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
