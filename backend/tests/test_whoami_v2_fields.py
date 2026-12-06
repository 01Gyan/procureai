"""T31 MVP-3 Phase 3.6a — GET /auth/me V2 extension tests.

Covers the approved 8 cases:
    1. V1 session retains the pre-MVP-3 three-key body exactly.
    2. V2 platform_super_admin → role + organization_id populated.
    3. V2 buyer_owner_admin → role + organization_id populated.
    4. V2 supplier_owner_admin → role + organization_id populated.
    5. Missing session → 401.
    6. Invalid cookie bytes → 401.
    7. Tampered signature → 401.
    8. Client-supplied role / organization_id via body / query / header
       is ignored — the response reflects only the signed cookie.

The scope says "run the existing login and session regression tests" —
those live in `tests/test_session_v1_v2.py`, `tests/test_login_org.py`
and `tests/test_admin_auth.py`; this file is additive only.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    _issue_session_v2,
)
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
from app.security.passwords import hash_password

# Matches conftest.py's PROCUREAI_SESSION_SECRET.
_SECRET = "test-session-secret-0123456789abcdef"

# One Argon2 hash reused across all factory calls — the password itself
# is never checked here, only the shape of the response.
_PASSWORD_HASH = hash_password("unused-in-whoami-tests")


# ---------- Factories ------------------------------------------------------


def _mk_org(
    db: Session,
    kind: OrganizationKind,
    *,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(
        kind=kind.value,
        name=f"{kind.value}-{uuid.uuid4()}",
        status=status.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_user(db: Session) -> User:
    user = User(
        email=f"u-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
        status=UserStatus.ACTIVE.value,
    )
    db.add(user)
    db.flush()
    return user


def _mk_membership(
    db: Session, *, user: User, organization: Organization, role: MembershipRole,
) -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user.id, organization_id=organization.id, role=role.value,
    )
    db.add(m)
    db.flush()
    return m


def _inject_v2_cookie(
    client: TestClient,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: MembershipRole,
    username: str = "whoami-tester@example.com",
) -> str:
    """Set the SESSION cookie + CSRF cookie on ``client`` by signing a
    V2 payload directly. CSRF is not required on GET; it's set only for
    parity with the real browser flow."""
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user_id,
        current_org_id=org_id,
        role=role.value,
        username=username,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return csrf


# ---------- 1. V1 session preserves pre-MVP-3 body exactly ----------------


def test_1_v1_session_response_shape_unchanged(client: TestClient) -> None:
    # `client` logs in as testuser1 via /auth/login (V1).
    resp = client.get("/auth/me")

    assert resp.status_code == 200
    body = resp.json()
    # V1 body MUST be exactly the three pre-MVP-3 keys — the new optional
    # fields must be excluded from the wire.
    assert set(body.keys()) == {
        "username", "csrf_token", "shared_credential_warning",
    }
    assert body["username"] == "testuser1"
    assert "role" not in body
    assert "organization_id" not in body


# ---------- 2. V2 platform_super_admin ------------------------------------


@pytest.mark.parametrize(
    "kind,role",
    [
        (OrganizationKind.PLATFORM, MembershipRole.PLATFORM_SUPER_ADMIN),
        (OrganizationKind.BUYER, MembershipRole.BUYER_OWNER_ADMIN),
        (OrganizationKind.SUPPLIER, MembershipRole.SUPPLIER_OWNER_ADMIN),
    ],
    ids=["platform_super_admin", "buyer_owner_admin", "supplier_owner_admin"],
)
def test_2_3_4_v2_session_includes_role_and_org_id(
    anonymous_client: TestClient,
    db_session: Session,
    kind: OrganizationKind,
    role: MembershipRole,
) -> None:
    """Cases 2–4 share a single parametrised body — each V2 role returns
    the exact role + org_id the signed cookie carries."""
    user = _mk_user(db_session)
    org = _mk_org(db_session, kind)
    _mk_membership(db_session, user=user, organization=org, role=role)

    _inject_v2_cookie(
        anonymous_client,
        user_id=user.id,
        org_id=org.id,
        role=role,
        username=user.email,
    )

    resp = anonymous_client.get("/auth/me")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["username"] == user.email
    assert body["role"] == role.value
    assert body["organization_id"] == str(org.id)
    # Full key set — no leak of password_hash, session secret, or internal state.
    assert set(body.keys()) == {
        "username", "csrf_token", "shared_credential_warning",
        "role", "organization_id",
    }


# ---------- 5. Missing session ---------------------------------------------


def test_5_missing_session_returns_401(anonymous_client: TestClient) -> None:
    resp = anonymous_client.get("/auth/me")
    assert resp.status_code == 401
    assert resp.json() == {"detail": "authentication_required"}


# ---------- 6. Invalid cookie bytes ---------------------------------------


def test_6_invalid_cookie_returns_401(anonymous_client: TestClient) -> None:
    anonymous_client.cookies.set(SESSION_COOKIE, "not-a-valid-cookie")
    resp = anonymous_client.get("/auth/me")
    assert resp.status_code == 401
    assert resp.json() == {"detail": "authentication_required"}


# ---------- 7. Tampered signature ------------------------------------------


def test_7_tampered_signature_returns_401(
    anonymous_client: TestClient,
) -> None:
    # HMAC rejection happens strictly before any DB lookup, so no user /
    # org / membership rows are needed — this test stays green even on a
    # DB missing the tenancy tables.
    cookie, _csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=uuid.uuid4(), current_org_id=uuid.uuid4(),
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username="tampered@example.com",
    )
    payload_b64, sig_b64 = cookie.split(".", 1)
    # Flip a MIDDLE signature character — the last b64 char's low bits are
    # padding for the 32-byte HMAC (43 chars × 6 bits = 258, 2 padding bits),
    # so flipping 'A' → 'B' there decodes to the same bytes and HMAC compares
    # equal (flaky). A middle char's 6 bits all land in decoded bytes.
    mid = len(sig_b64) // 2
    bad_mid = "A" if sig_b64[mid] != "A" else "B"
    tampered = f"{payload_b64}.{sig_b64[:mid]}{bad_mid}{sig_b64[mid + 1:]}"
    anonymous_client.cookies.set(SESSION_COOKIE, tampered)

    resp = anonymous_client.get("/auth/me")
    assert resp.status_code == 401
    assert resp.json() == {"detail": "authentication_required"}


# ---------- 8. Client cannot override role / organization_id -------------


def test_8_client_cannot_override_role_or_organization_id(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Cookie is signed for a buyer_owner_admin. Client sends crafted
    query, body and header trying to claim platform_super_admin; the
    response must still reflect the cookie's signed role / org_id."""
    user = _mk_user(db_session)
    buyer_org = _mk_org(db_session, OrganizationKind.BUYER)
    _mk_membership(
        db_session, user=user, organization=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    _inject_v2_cookie(
        anonymous_client,
        user_id=user.id, org_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN,
        username=user.email,
    )

    attacker_org_id = str(uuid.uuid4())

    # Query-string injection attempt.
    resp_q = anonymous_client.get(
        "/auth/me",
        params={
            "role": MembershipRole.PLATFORM_SUPER_ADMIN.value,
            "organization_id": attacker_org_id,
        },
    )
    assert resp_q.status_code == 200
    assert resp_q.json()["role"] == MembershipRole.BUYER_OWNER_ADMIN.value
    assert resp_q.json()["organization_id"] == str(buyer_org.id)

    # Header injection attempt — random header names Starlette will pass through.
    resp_h = anonymous_client.get(
        "/auth/me",
        headers={
            "X-Role": MembershipRole.PLATFORM_SUPER_ADMIN.value,
            "X-Organization-Id": attacker_org_id,
        },
    )
    assert resp_h.status_code == 200
    assert resp_h.json()["role"] == MembershipRole.BUYER_OWNER_ADMIN.value
    assert resp_h.json()["organization_id"] == str(buyer_org.id)

    # GET body is not spec-standard but httpx allows it; FastAPI ignores
    # it since the endpoint declares no body parameter.
    resp_b = anonymous_client.request(
        "GET",
        "/auth/me",
        json={
            "role": MembershipRole.PLATFORM_SUPER_ADMIN.value,
            "organization_id": attacker_org_id,
        },
    )
    assert resp_b.status_code == 200
    assert resp_b.json()["role"] == MembershipRole.BUYER_OWNER_ADMIN.value
    assert resp_b.json()["organization_id"] == str(buyer_org.id)
