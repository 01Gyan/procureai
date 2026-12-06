"""DB-free fakes for MCP tenant-binding tests (not collected: leading underscore).

``FakeDB.get(Model, key)`` mimics ``Session.get`` for exactly the rows the
T31 gate and project-ownership check read. Nothing here opens a connection.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from app.mcp.auth import mint_token
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.project import Project
from app.models.user import User

SECRET = "t" * 48  # test-only signing key, never a real secret
RESOURCE = "http://127.0.0.1:8001"
SCOPES = ["procureai.read"]


def settings(**overrides: Any) -> SimpleNamespace:
    base = dict(
        mcp_http_enabled=True, mcp_http_host="127.0.0.1", mcp_http_port=8001,
        mcp_http_token_secret=SECRET, mcp_http_token_ttl_seconds=600,
        mcp_http_required_scopes=",".join(SCOPES), mcp_http_issuer_url=RESOURCE,
        mcp_http_resource_url=RESOURCE,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class FakeDB:
    def __init__(self) -> None:
        self.rows: dict[tuple[type, Any], Any] = {}
        self.rolled_back = 0

    def get(self, model: type, key: Any) -> Any:
        return self.rows.get((model, key))

    def rollback(self) -> None:
        self.rolled_back += 1

    # identity builders -------------------------------------------------
    def org(self, kind: str, status: str = "active") -> UUID:
        oid = uuid4()
        self.rows[(Organization, oid)] = SimpleNamespace(id=oid, kind=kind, status=status)
        return oid

    def member(self, org_id: UUID, role: str, *, user_status: str = "active") -> UUID:
        uid = uuid4()
        self.rows[(User, uid)] = SimpleNamespace(id=uid, status=user_status)
        self.rows[(OrganizationMembership, (uid, org_id))] = SimpleNamespace(role=role)
        return uid

    def project(self, org_id: UUID) -> UUID:
        pid = uuid4()
        self.rows[(Project, pid)] = SimpleNamespace(id=pid, organization_id=org_id)
        return pid


class FakeSessionCM:
    def __init__(self, db: FakeDB) -> None:
        self.db = db

    def __enter__(self) -> FakeDB:
        return self.db

    def __exit__(self, *_a: Any) -> bool:
        return False


def token(uid: UUID, org: UUID, role: str, *, ttl: int = 600, secret: str = SECRET) -> str:
    tok, _ = mint_token(secret=secret, user_id=uid, organization_id=org, role=role,
                        scopes=SCOPES, audience=RESOURCE, ttl_seconds=ttl)
    return tok


def expired_token(uid: UUID, org: UUID, role: str) -> str:
    """Correctly signed but expired (iat/exp in the past)."""
    import base64
    import hashlib
    import hmac
    import json

    now = int(time.time())
    body = json.dumps({"sub": str(uid), "iat": now - 1200, "exp": now - 600, "scope": SCOPES,
                       "aud": RESOURCE, "org": str(org), "role": role}, separators=(",", ":")).encode()
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    return f"{b64(body)}.{b64(hmac.new(SECRET.encode(), body, hashlib.sha256).digest())}"


def envelope(**kw: Any) -> dict[str, Any]:
    return {"envelope_version": "1.0", "status": "ok", "payload": kw}
