"""T31 MVP-3 Phase 3.6a — require_platform_super_admin unit tests.

The dependency is exercised as a plain function with a stub Request +
Settings and the real nested-savepoint ``db_session`` fixture, so each
case is isolated from the FastAPI dependency system and from the app's
wider routing. Every write rolls back at teardown — the ``procureai``
(or test-pointed) database is never permanently touched.

Cases match the approved 15-case plan. All rejection cases must return
``HTTPException(status=403, detail='platform_admin_required')`` — any
information-leaking variation would be a security regression.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.auth import SESSION_COOKIE, _issue_session, _issue_session_v2
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User, UserStatus
from app.security.admin_auth import require_platform_super_admin
from app.security.passwords import hash_password

# Matches conftest.py's PROCUREAI_SESSION_SECRET.
_SECRET = "test-session-secret-0123456789abcdef"
_TTL = 28800

# Argon2 is intentionally slow — hash once, reuse across every user factory
# call so 15 tests do not pay 15× the KDF cost.
_PASSWORD_HASH = hash_password("unused-in-admin-auth-tests")


class _Req:
    """Minimal stand-in for ``fastapi.Request`` — only ``.cookies`` is read
    by ``_parse_request_session``."""

    def __init__(self, cookies: dict[str, str] | None = None) -> None:
        self.cookies = cookies or {}


class _Settings:
    procureai_session_secret = _SECRET
    procureai_session_ttl_seconds = _TTL


# ---------- Factories ------------------------------------------------------


def _mk_platform_org(
    db: Session,
    *,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"Platform-{uuid.uuid4()}",
        status=status.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_buyer_org(db: Session) -> Organization:
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"Buyer-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_user(
    db: Session,
    *,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    user = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
        status=status.value,
    )
    db.add(user)
    db.flush()
    return user


def _mk_membership(
    db: Session,
    *,
    user: User,
    organization: Organization,
    role: MembershipRole = MembershipRole.PLATFORM_SUPER_ADMIN,
) -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role=role.value,
    )
    db.add(m)
    db.flush()
    return m


def _v2_cookie(
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: str = MembershipRole.PLATFORM_SUPER_ADMIN.value,
) -> str:
    cookie, _csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user_id,
        current_org_id=org_id,
        role=role,
        username=f"{user_id}@example.com",
    )
    return cookie


def _assert_rejected(req: _Req, db_session: Session) -> None:
    """Every rejection path must emit the same generic 403."""
    with pytest.raises(HTTPException) as exc:
        require_platform_super_admin(req, _Settings(), db_session)  # type: ignore[arg-type]
    assert exc.value.status_code == 403
    assert exc.value.detail == "platform_admin_required"


# ---------- 1. Happy path --------------------------------------------------


def test_1_valid_platform_super_admin_accepted(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    _mk_membership(db_session, user=user, organization=org)
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, org.id)})

    result = require_platform_super_admin(req, _Settings(), db_session)  # type: ignore[arg-type]

    assert result.legacy_mode is False
    assert result.role == MembershipRole.PLATFORM_SUPER_ADMIN.value
    assert result.user_id == user.id
    assert result.current_org_id == org.id


# ---------- 2. Missing session ---------------------------------------------


def test_2_missing_session_rejected(db_session: Session) -> None:
    _assert_rejected(_Req({}), db_session)


# ---------- 3. Invalid session ---------------------------------------------


def test_3_invalid_session_rejected(db_session: Session) -> None:
    _assert_rejected(_Req({SESSION_COOKIE: "not-a-valid-cookie"}), db_session)
    _assert_rejected(
        _Req({SESSION_COOKIE: "aGVsbG8.d29ybGQ"}),  # valid b64 but bad HMAC
        db_session,
    )


# ---------- 4. Legacy V1 session rejected ---------------------------------


def test_4_legacy_v1_session_rejected(db_session: Session) -> None:
    # A V1 cookie is fully signed and TTL-valid — the only way to reject
    # it is the dep's own legacy_mode check.
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    _assert_rejected(_Req({SESSION_COOKIE: cookie}), db_session)


# ---------- 5. V2 payload claiming legacy=true cannot authenticate --------


def test_5_v2_cookie_with_legacy_true_rejected(db_session: Session) -> None:
    # _issue_session_v2 hardcodes legacy=False; forge a V2 payload with
    # legacy=True so _read_v2_payload returns None → _parse_request_session
    # returns None → dep rejects with the same generic 403. Pins that the
    # SessionUser.legacy_mode guard is not bypassable by a tampered payload.
    payload_body = json.dumps(
        {
            "v": 2,
            "user_id": str(uuid.uuid4()),
            "org_id": str(uuid.uuid4()),
            "role": MembershipRole.PLATFORM_SUPER_ADMIN.value,
            "iat": int(time.time()),
            "nonce": "n",
            "legacy": True,
            "username": "x@example.com",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload = bytes([0x02]) + payload_body
    sig = hmac.new(_SECRET.encode("utf-8"), payload, hashlib.sha256).digest()

    def _b64(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")

    cookie = f"{_b64(payload)}.{_b64(sig)}"
    _assert_rejected(_Req({SESSION_COOKIE: cookie}), db_session)


# ---------- 6. Buyer role rejected ----------------------------------------


def test_6_buyer_role_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, role=MembershipRole.BUYER_OWNER_ADMIN.value,
    )})
    _assert_rejected(req, db_session)


# ---------- 7. Supplier role rejected -------------------------------------


def test_7_supplier_role_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, role=MembershipRole.SUPPLIER_OWNER_ADMIN.value,
    )})
    _assert_rejected(req, db_session)


# ---------- 8. Inactive (suspended) user ----------------------------------


def test_8_inactive_user_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session, status=UserStatus.SUSPENDED)
    _mk_membership(db_session, user=user, organization=org)
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, org.id)})
    _assert_rejected(req, db_session)


# ---------- 9. Suspended Platform organization ----------------------------


def test_9_suspended_platform_org_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session, status=OrganizationStatus.SUSPENDED)
    user = _mk_user(db_session)
    _mk_membership(db_session, user=user, organization=org)
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, org.id)})
    _assert_rejected(req, db_session)


# ---------- 10. Non-Platform organization ---------------------------------


def test_10_non_platform_org_rejected(db_session: Session) -> None:
    buyer_org = _mk_buyer_org(db_session)
    user = _mk_user(db_session)
    # Contrived defence-in-depth: platform_super_admin role on a buyer org.
    _mk_membership(db_session, user=user, organization=buyer_org)
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, buyer_org.id)})
    _assert_rejected(req, db_session)


# ---------- 11. Missing membership ----------------------------------------


def test_11_missing_membership_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    # Deliberately no membership row.
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, org.id)})
    _assert_rejected(req, db_session)


# ---------- 12. Wrong membership role (cookie role != DB role) ------------


def test_12_wrong_membership_role_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    # Cookie still claims platform_super_admin, DB stores something lesser.
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, org.id)})
    _assert_rejected(req, db_session)


# ---------- 13. Session user_id mismatch (user row absent) ----------------


def test_13_session_user_id_mismatch_rejected(db_session: Session) -> None:
    org = _mk_platform_org(db_session)
    fake_user_id = uuid.uuid4()
    req = _Req({SESSION_COOKIE: _v2_cookie(fake_user_id, org.id)})
    _assert_rejected(req, db_session)


# ---------- 14. Session organization_id mismatch (org row absent) ---------


def test_14_session_organization_id_mismatch_rejected(
    db_session: Session,
) -> None:
    user = _mk_user(db_session)
    fake_org_id = uuid.uuid4()
    req = _Req({SESSION_COOKIE: _v2_cookie(user.id, fake_org_id)})
    _assert_rejected(req, db_session)


# ---------- 15. Revoked membership rejected on the very next call --------


def test_15_revoked_membership_rejected_immediately(
    db_session: Session,
) -> None:
    org = _mk_platform_org(db_session)
    user = _mk_user(db_session)
    membership = _mk_membership(db_session, user=user, organization=org)
    cookie = _v2_cookie(user.id, org.id)
    req = _Req({SESSION_COOKIE: cookie})

    # First call succeeds — proves the setup is valid.
    accepted = require_platform_super_admin(req, _Settings(), db_session)  # type: ignore[arg-type]
    assert accepted.role == MembershipRole.PLATFORM_SUPER_ADMIN.value

    # Revoke the membership while the session cookie is still valid.
    db_session.delete(membership)
    db_session.flush()

    # Second call with the SAME cookie must now be rejected immediately —
    # no need to wait for cookie TTL.
    _assert_rejected(req, db_session)
