"""FastAPI application entry point for ProcureAI 2.0.

This is a minimal skeleton: it exposes a single health-check endpoint and wires in
configuration. It contains **no business logic** yet — no document ingestion, matching,
anomaly detection, compliance checks or database access.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.base import BaseHTTPMiddleware

from .api import admin as admin_api
from .api import anomaly as anomaly_api
from .api import auth as auth_api
from .api import documents as documents_api
from .api import matches as matches_api
from .api import projects as projects_api
from .api import reviews as reviews_api
from .api import speccheck as speccheck_api
from .api import suppliers as suppliers_api
from .auth import CSRF_HEADER, csrf_middleware, require_session
from .security.admin_auth import require_platform_super_admin
from .config import get_settings
from .db.session import get_engine

_settings = get_settings()
_production = _settings.app_env == "production"

# Fail fast on half-configured slots or duplicate usernames so a bad deploy
# never serves traffic with a surprising auth map. Empty map (no slots set)
# is allowed here — verify_password still refuses every login attempt.
_settings.credentials()

app = FastAPI(
    title="ProcureAI 2.0 API",
    version="0.0.0",
    description=(
        "Evidence-driven procurement decision-support API (skeleton). "
        "Decision-support only: a human reviews and approves all decisions."
    ),
    # Hide the API surface from unauthenticated scanners in production.
    docs_url=None if _production else "/docs",
    redoc_url=None if _production else "/redoc",
    openapi_url=None if _production else "/openapi.json",
)

# CSRF guard registered OUTSIDE CORS so the preflight OPTIONS short-circuits
# through CORS first (CORS middleware is added second → runs outermost).
app.add_middleware(BaseHTTPMiddleware, dispatch=csrf_middleware)

# CORS — env-driven. Tight methods/headers; credentials:true for the cookie.
_allowed = [o.strip() for o in _settings.allowed_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", CSRF_HEADER],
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
            conn.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            # Do not leak the exception class or DB name to anonymous callers.
            detail={"status": "unreachable"},
        )
    return DatabaseHealthResponse(status="ok", database="ok")


# --- Routers ---
# Auth routes are public (login creates the session; logout/me are gated
# individually on the dependency inside auth_api).
app.include_router(auth_api.router)
# Everything else requires a valid session cookie. Router-level dependency
# attaches require_session to every endpoint inside each router.
_PROTECTED = [Depends(require_session)]
app.include_router(projects_api.router, dependencies=_PROTECTED)
app.include_router(suppliers_api.router, dependencies=_PROTECTED)
app.include_router(documents_api.router, dependencies=_PROTECTED)
app.include_router(matches_api.router, dependencies=_PROTECTED)
app.include_router(speccheck_api.router, dependencies=_PROTECTED)
app.include_router(anomaly_api.router, dependencies=_PROTECTED)
app.include_router(reviews_api.router, dependencies=_PROTECTED)
# Platform Admin endpoints — gated by the V2-aware admin dependency,
# NOT by the V1 require_session business gate. The admin router is
# registered with its own `dependencies=[...]` so it stays isolated
# from the business `_PROTECTED` list.
app.include_router(
    admin_api.router,
    dependencies=[Depends(require_platform_super_admin)],
)
