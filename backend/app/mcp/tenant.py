"""Per-invocation MCP tenant gate — identical rules for HTTP and stdio.

Every tool call:

1. reads the raw bearer token from its transport — HTTP: the token the SDK
   auth middleware already accepted; stdio: ``PROCUREAI_MCP_TOKEN`` in the
   server process environment (set by the MCP client that launches it);
2. re-verifies signature, expiry, audience, scopes and the identity claims
   (``app.mcp.auth``) — so a stdio token is held to exactly the HTTP rules;
3. re-runs the T31 gate (``resolve_tenant``): active user, active
   organization, membership exists, membership role == signed role,
   role↔organization-kind matrix, per-tool role allow-list;
4. the caller then checks project ownership against the RESULT's
   organization id. No tool accepts an organization id or role argument.

Any failure → ``TenantAccessDenied`` → one generic ``unauthorized`` envelope.
"""

from __future__ import annotations

import os
from typing import Any
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token

from app.mcp.auth import BearerTokenVerifier
from app.models.organization_membership import MembershipRole
from app.security.tenant_auth import TenantAccessDenied, TenantContext, resolve_tenant

STDIO_TOKEN_ENV = "PROCUREAI_MCP_TOKEN"
MIN_SECRET_LEN = 32

# Buyer read roles — the same allow-list read_v2 uses for these data. Supplier
# roles are excluded from every tool: each one reads buyer evaluations or
# competing quotations. Platform roles are excluded (allow_platform=False):
# platform organizations own no projects, and T31 opts them in per endpoint only.
_BUYER_READ = frozenset({
    MembershipRole.BUYER_OWNER_ADMIN.value,
    MembershipRole.PROCUREMENT_OFFICER.value,
    MembershipRole.BUYER_APPROVER.value,
})
TOOL_ROLES: dict[str, frozenset[str]] = {
    "riskgraph.get": _BUYER_READ,
    "decisions.scores": _BUYER_READ,
    "bidlevel.get": _BUYER_READ,
    "anomaly.flags.list": _BUYER_READ,
    "compliance.checks.list": _BUYER_READ,
    "leadtime.predict": _BUYER_READ,
    "schedule.risk.assess": _BUYER_READ,
    "speccheck.semantic.evaluate": _BUYER_READ,
    "matching.rerank": _BUYER_READ,
    "alternatives.find": _BUYER_READ,
    "supplier.prequalify": _BUYER_READ,
}
# Roles that may be issued a token: those that can call at least one tool.
TOKEN_ROLES: frozenset[str] = frozenset().union(*TOOL_ROLES.values())


def http_token() -> str | None:
    access = get_access_token()
    return access.token if access is not None else None


def stdio_token() -> str | None:
    return os.environ.get(STDIO_TOKEN_ENV) or None


def verifier_from_settings(settings: Any) -> BearerTokenVerifier | None:
    """None (→ deny everything) unless signing is fully configured."""
    secret = getattr(settings, "mcp_http_token_secret", "") or ""
    resource = getattr(settings, "mcp_http_resource_url", "") or ""
    scopes = [s.strip() for s in (getattr(settings, "mcp_http_required_scopes", "") or "").split(",") if s.strip()]
    if len(secret) < MIN_SECRET_LEN or not resource or not scopes:
        return None
    return BearerTokenVerifier(secret=secret, resource_url=resource, required_scopes=scopes)


def authorize(db: Any, raw_token: str | None, tool: str, settings: Any) -> TenantContext:
    roles = TOOL_ROLES.get(tool)
    verifier = verifier_from_settings(settings)
    if roles is None or verifier is None or not raw_token:
        raise TenantAccessDenied
    claims = verifier.decode(raw_token)
    if claims is None:
        raise TenantAccessDenied
    return resolve_tenant(
        db,
        user_id=UUID(claims["sub"]),
        organization_id=UUID(claims["org"]),
        claimed_role=claims["role"],
        allowed_roles=roles,
        allow_platform=False,
    )


__all__ = [
    "STDIO_TOKEN_ENV",
    "TOKEN_ROLES",
    "TOOL_ROLES",
    "authorize",
    "http_token",
    "stdio_token",
    "verifier_from_settings",
]
