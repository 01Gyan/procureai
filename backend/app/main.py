"""FastAPI application entry point for ProcureAI 2.0.

This is a minimal skeleton: it exposes a single health-check endpoint and wires in
configuration. It contains **no business logic** yet — no document ingestion, matching,
anomaly detection, compliance checks or database access.
"""

from __future__ import annotations

import logging

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import ProgrammingError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.base import BaseHTTPMiddleware

from .api import admin as admin_api
from .api import anomaly as anomaly_api
from .api import audit as audit_api
from .api import auth as auth_api
from .api import documents as documents_api
from .api import intelligence as intelligence_api
from .api import matches as matches_api
from .api import mcp_tokens as mcp_tokens_api
from .api import platform_admin as platform_admin_api
from .api import platform_projects as platform_projects_api
from .api import platform_ops as platform_ops_api
from .api import projects as projects_api
from .api import read_v2 as read_v2_api
from .api import registration as registration_api
from .api import reviews as reviews_api
from .api import speccheck as speccheck_api
from .api import supplier_portal as supplier_portal_api
from .api import suppliers as suppliers_api
from .api import write_v2 as write_v2_api
from .auth import CSRF_HEADER, csrf_middleware, require_session
from .middleware.request_id import request_id_middleware
from .security.admin_auth import require_platform_admin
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

# Features whose tables come from the not-yet-applied migration 20261207_0013
# (supplier portal, milestones/deliveries, agent_run traces, workers) answer a
# clear 503 instead of a 500. No data is invented; the request simply cannot
# run until the operator applies the migration.
_UNDEFINED_TABLE = "42P01"


@app.exception_handler(ProgrammingError)
async def _pending_migration(_request: Request, exc: ProgrammingError) -> JSONResponse:
    if getattr(exc.orig, "sqlstate", None) == _UNDEFINED_TABLE:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "feature_pending_migration", "migration": "20261207_0013"},
        )
    raise exc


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

# Request-ID — registered LAST so it is the OUTERMOST middleware. Every
# request gets a stable request.state.request_id for audit attribution
# before any inner middleware or route handler runs; the echoed header
# wraps every response, including CORS preflights.
app.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)


_log = logging.getLogger(__name__)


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
    except SQLAlchemyError as exc:
        # TEMPORARY diagnostic (remove after triage): log only the SQLAlchemy
        # exception class and the SQLSTATE from the wrapped DBAPI error, if any.
        # Never log exc.args, str(exc), tracebacks, statements, URLs, or env.
        orig = getattr(exc, "orig", None)
        sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        _log.warning(
            "health_db failed exc_class=%s sqlstate=%s",
            type(exc).__name__,
            sqlstate if sqlstate else "none",
        )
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
# Public self-registration + invitation accept (Phase 3.6h). No session
# required; CSRF middleware exempts /register* paths (see auth.py).
app.include_router(registration_api.public_router)
# Everything else requires a valid session cookie. Router-level dependency
# attaches require_session (alias of require_legacy_v1_session) to every
# endpoint inside each router — these are the V1-legacy business routes.
# Each router is a candidate for migration to require_v2_tenant_scope
# (app/security/tenant_auth.py) as Phase 3.6e Step 4+ rolls out.
_PROTECTED = [Depends(require_session)]
app.include_router(projects_api.router, dependencies=_PROTECTED)
app.include_router(suppliers_api.router, dependencies=_PROTECTED)
app.include_router(documents_api.router, dependencies=_PROTECTED)
app.include_router(matches_api.router, dependencies=_PROTECTED)
app.include_router(speccheck_api.router, dependencies=_PROTECTED)
app.include_router(anomaly_api.router, dependencies=_PROTECTED)
app.include_router(reviews_api.router, dependencies=_PROTECTED)
# V2 tenant-aware write endpoints (Phase 3.6e Step 4). Each endpoint in
# write_v2.router declares its own require_v2_tenant_scope(...) dep, so
# no router-level dependency is attached here — the global V1 _PROTECTED
# list is NOT applied. Current routes: POST /projects, /documents,
# /suppliers. GET / PUT / DELETE on the same prefixes remain on V1
# inside the legacy routers above.
app.include_router(write_v2_api.router)
# V2 tenant-aware read endpoints (Phase 3.6e-06C/06D). 06C: GET /projects,
# GET /projects/{id}/documents, GET /suppliers. 06D: project-scoped
# boq-items, quote-items, bidlevel, matches, compliance-checks, reviews,
# anomaly-flags, riskgraph, decisions/scores, documents/{id}/content.
# Each endpoint declares its own require_v2_tenant_scope(roles=_BUYER_READS)
# dep + verifies the project belongs to the caller's tenant (opaque 404 on
# cross-tenant). NOT under _PROTECTED.
app.include_router(read_v2_api.router)
# V2 tenant-aware audit reader (Phase 3.6f-05). Endpoint declares its
# own require_v2_tenant_scope dep; not under _PROTECTED.
app.include_router(audit_api.router)
# T20–T29: buyer intelligence, supplier portal, platform-ops (read-only).
# Each endpoint declares its own require_v2_tenant_scope dep; not under _PROTECTED.
app.include_router(intelligence_api.router)
app.include_router(supplier_portal_api.router)
app.include_router(platform_ops_api.router)
# MCP token issuance behind the T31 session gate (own dependency; not under _PROTECTED).
app.include_router(mcp_tokens_api.router)
# Platform Admin endpoints — gated by the V2-aware admin dependency,
# NOT by the V1 require_session business gate. Router level admits Super
# Admin OR Admin (support_coordination_admin); every endpoint that changes
# organizations / users / memberships also declares the Super-Admin-only
# dependency itself, so Admin is read-only there.
app.include_router(
    admin_api.router,
    dependencies=[Depends(require_platform_admin)],
)
# Platform Admin registration / invitation management (Phase 3.6h).
# Admin may review buyer/supplier registrations and invite buyer/supplier
# users (the invitation schema excludes platform roles).
app.include_router(
    registration_api.admin_router,
    dependencies=[Depends(require_platform_admin)],
)
# Platform overview, invitation list/revoke, org members, platform audit and
# read-only settings. Super-Admin-only endpoints declare that gate themselves.
app.include_router(
    platform_admin_api.router,
    dependencies=[Depends(require_platform_admin)],
)
# Cross-tenant project view: Super Admin only (each endpoint re-checks).
app.include_router(
    platform_projects_api.router,
    dependencies=[Depends(require_platform_admin)],
)
