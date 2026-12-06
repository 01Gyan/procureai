"""Issue MCP access tokens to an authenticated T31 session.

The identity in the token (user, organization, role) is taken ONLY from
the ``TenantContext`` that ``require_v2_tenant_scope`` built after
re-checking the signed session against the DB (active user, active
organization, membership, role↔kind matrix). Nothing in the request body
can choose the organization or role. The MCP gate re-runs the same checks
on every tool call, so later deactivation or role change revokes the token.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import get_db
from app.mcp.auth import mint_token
from app.mcp.tenant import TOKEN_ROLES, verifier_from_settings
from app.models.organization_membership import MembershipRole
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.services.audit import emit_audit

router = APIRouter(prefix="/mcp", tags=["mcp"])

_ISSUE_ROLES = [MembershipRole(r) for r in sorted(TOKEN_ROLES)]


class McpTokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: int
    organization_id: uuid.UUID
    role: str
    scopes: list[str]


@router.post("/tokens", response_model=McpTokenOut, status_code=status.HTTP_201_CREATED)
def issue_mcp_token(
    request: Request,
    response: Response,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ISSUE_ROLES)),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> McpTokenOut:
    if verifier_from_settings(settings) is None:
        # Fail closed: no signing secret / audience configured on this server.
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="mcp_tokens_not_configured")
    assert tenant.user_id is not None and tenant.role is not None  # guaranteed by the dependency
    scopes = [s.strip() for s in settings.mcp_http_required_scopes.split(",") if s.strip()]
    token, exp = mint_token(
        secret=settings.mcp_http_token_secret,
        user_id=tenant.user_id,
        organization_id=tenant.organization_id,
        role=tenant.role,
        scopes=scopes,
        audience=settings.mcp_http_resource_url,
        ttl_seconds=settings.mcp_http_token_ttl_seconds,
    )
    emit_audit(db, tenant=tenant, action="mcp_access.granted", entity_type="user", entity_id=tenant.user_id,
               metadata={"role": tenant.role}, request_id=getattr(request.state, "request_id", None))
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return McpTokenOut(access_token=token, expires_at=exp, organization_id=tenant.organization_id,
                       role=tenant.role, scopes=scopes)
