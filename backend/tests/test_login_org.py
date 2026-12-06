"""T31 MVP-3 Phase 3.4 — POST /auth/login/org integration tests.

Uses the shared ``anonymous_client`` fixture (nested-savepoint DB
session). Factories build each test's own user / org / membership in a
transaction that rolls back after the test.

Covers the approved 17-case plan, grouped:
    1–8    Happy path + generic 401 for every rejection branch.
    9      Response body byte-identical across 2–8.
    10–14  Exactly-one-Argon2-verify-per-attempt in all branches.
    15     Rate limit 429 and reset() on success.
    16     V2 session rejected on business routes (Phase 3.3 boundary).
    17     Legacy /auth/login regression, role-in-body rejected,
           CSRF-exempt path honoured.
"""

from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _read_session
from app.config import get_settings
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

# Pre-computed once so 17 tests don't pay 17× the Argon2 cost.
_REAL_PASSWORD = "s3cret!Password"
_REAL_HASH = hash_password(_REAL_PASSWORD)


@pytest.fixture(autouse=True)
def _reset_login_rate_limiter() -> Iterator[None]:
    """Clear the module-level limiter between tests so one test's
    attempts don't throttle the next."""
    from app.api.auth import _LOGIN_RATE_LIMITER

    _LOGIN_RATE_LIMITER._state.clear()
    _LOGIN_RATE_LIMITER._last_sweep = (
        _LOGIN_RATE_LIMITER._now() - _LOGIN_RATE_LIMITER._sweep_cooldown
    )
    yield
    _LOGIN_RATE_LIMITER._state.clear()


# ---------- Factories ------------------------------------------------------


def _mk_user(
    db: Session,
    *,
    email: str = "alice@example.com",
    status: UserStatus = UserStatus.ACTIVE,
    password_hash: str = _REAL_HASH,
) -> User:
    user = User(email=email, password_hash=password_hash, status=status.value)
    db.add(user)
    db.flush()
    return user


def _mk_org(
    db: Session,
    *,
    name: str = "Acme Buyer",
    kind: OrganizationKind = OrganizationKind.BUYER,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(kind=kind.value, name=name, status=status.value)
    db.add(org)
    db.flush()
    return org


def _mk_membership(
    db: Session,
    *,
    user: User,
    organization: Organization,
    role: MembershipRole = MembershipRole.PROCUREMENT_OFFICER,
) -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role=role.value,
    )
    db.add(m)
    db.flush()
    return m


def _valid_body(user: User, org: Organization) -> dict:
    return {
        "email": user.email,
        "password": _REAL_PASSWORD,
        "organization_id": str(org.id),
    }


# ---------- 1. Happy path --------------------------------------------------


def test_1_valid_login_issues_v2_session_and_returns_csrf(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )

    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 200, resp.text
    assert resp.json().get("csrf_token")

    session_cookie = anonymous_client.cookies.get(SESSION_COOKIE)
    assert session_cookie
    assert anonymous_client.cookies.get(CSRF_COOKIE)

    settings = get_settings()
    parsed = _read_session(
        settings.procureai_session_secret,
        session_cookie,
        settings.procureai_session_ttl_seconds,
    )
    assert parsed is not None
    assert parsed.legacy_mode is False
    assert parsed.user_id == user.id
    assert parsed.current_org_id == org.id
    assert parsed.role == MembershipRole.BUYER_OWNER_ADMIN.value
    assert parsed.username == user.email


# ---------- 2–8. Each rejection branch returns generic 401 ----------------


def test_2_wrong_password(anonymous_client, db_session):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)

    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": user.email,
            "password": "not-the-password",
            "organization_id": str(org.id),
        },
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_3_unknown_email(anonymous_client, db_session):
    org = _mk_org(db_session)
    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": "ghost@nowhere.example",
            "password": "anything",
            "organization_id": str(org.id),
        },
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_4_suspended_user(anonymous_client, db_session):
    user = _mk_user(db_session, status=UserStatus.SUSPENDED)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_5_pending_verification_user(anonymous_client, db_session):
    user = _mk_user(db_session, status=UserStatus.PENDING_VERIFICATION)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_6_suspended_organization(anonymous_client, db_session):
    user = _mk_user(db_session)
    org = _mk_org(db_session, status=OrganizationStatus.SUSPENDED)
    _mk_membership(db_session, user=user, organization=org)
    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_7_unknown_organization_id(anonymous_client, db_session):
    user = _mk_user(db_session)
    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": user.email,
            "password": _REAL_PASSWORD,
            "organization_id": str(uuid.uuid4()),  # no such org
        },
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


def test_8_missing_membership(anonymous_client, db_session):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    # Deliberately NO membership row.
    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}


# ---------- 9. Generic error body identical across every rejection --------


def test_9_response_body_identical_across_every_rejection(
    anonymous_client, db_session,
):
    good_user = _mk_user(db_session, email="good@example.com")
    sus_user = _mk_user(
        db_session, email="sus@example.com", status=UserStatus.SUSPENDED,
    )
    active_org = _mk_org(db_session, name="Active")
    sus_org = _mk_org(
        db_session, name="Suspended", status=OrganizationStatus.SUSPENDED,
    )
    no_member_org = _mk_org(db_session, name="NoMembership")
    _mk_membership(db_session, user=good_user, organization=active_org)
    _mk_membership(db_session, user=sus_user, organization=active_org)
    _mk_membership(db_session, user=good_user, organization=sus_org)

    cases = [
        # wrong password
        {"email": good_user.email, "password": "wrong",
         "organization_id": str(active_org.id)},
        # unknown email
        {"email": "unknown@example.com", "password": "x",
         "organization_id": str(active_org.id)},
        # suspended user
        {"email": sus_user.email, "password": _REAL_PASSWORD,
         "organization_id": str(active_org.id)},
        # suspended organization
        {"email": good_user.email, "password": _REAL_PASSWORD,
         "organization_id": str(sus_org.id)},
        # unknown organization
        {"email": good_user.email, "password": _REAL_PASSWORD,
         "organization_id": str(uuid.uuid4())},
        # missing membership
        {"email": good_user.email, "password": _REAL_PASSWORD,
         "organization_id": str(no_member_org.id)},
    ]

    from app.api.auth import _LOGIN_RATE_LIMITER
    seen = set()
    for i, body in enumerate(cases):
        # Clear the limiter between cases so none hits 429.
        _LOGIN_RATE_LIMITER._state.clear()
        resp = anonymous_client.post("/auth/login/org", json=body)
        assert resp.status_code == 401, f"case {i}: {resp.text}"
        seen.add(resp.content)
    assert len(seen) == 1, f"responses differ across rejections: {seen}"


# ---------- 10–14. Exactly ONE Argon2 verify per attempt ------------------


class _Spy:
    def __init__(self, return_value: bool) -> None:
        self.calls: list[tuple[str, str]] = []
        self._rv = return_value

    def __call__(self, password: str, password_hash: str) -> bool:
        self.calls.append((password, password_hash))
        return self._rv


def test_10_unknown_email_calls_verify_once_with_dummy_hash(
    anonymous_client, db_session, monkeypatch,
):
    org = _mk_org(db_session)
    from app.api import auth as api_auth

    spy = _Spy(return_value=False)
    monkeypatch.setattr(api_auth, "argon2_verify", spy)

    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": "ghost@nowhere.example",
            "password": "x",
            "organization_id": str(org.id),
        },
    )
    assert resp.status_code == 401
    assert len(spy.calls) == 1
    assert spy.calls[0][1] == api_auth._DUMMY_HASH


def test_11_wrong_password_calls_verify_once_with_real_hash(
    anonymous_client, db_session, monkeypatch,
):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    from app.api import auth as api_auth

    spy = _Spy(return_value=False)
    monkeypatch.setattr(api_auth, "argon2_verify", spy)

    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": user.email,
            "password": "wrong",
            "organization_id": str(org.id),
        },
    )
    assert resp.status_code == 401
    assert len(spy.calls) == 1
    assert spy.calls[0][1] == user.password_hash


def test_12_suspended_user_still_calls_verify_once_with_real_hash(
    anonymous_client, db_session, monkeypatch,
):
    user = _mk_user(db_session, status=UserStatus.SUSPENDED)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    from app.api import auth as api_auth

    # Spy returns True — even "correct password" must not let a suspended
    # user through; the status check happens AFTER the verify, which must
    # still run exactly once to equalise timing.
    spy = _Spy(return_value=True)
    monkeypatch.setattr(api_auth, "argon2_verify", spy)

    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert len(spy.calls) == 1
    assert spy.calls[0][1] == user.password_hash


def test_13_pending_verification_still_calls_verify_once_with_real_hash(
    anonymous_client, db_session, monkeypatch,
):
    user = _mk_user(db_session, status=UserStatus.PENDING_VERIFICATION)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    from app.api import auth as api_auth

    spy = _Spy(return_value=True)
    monkeypatch.setattr(api_auth, "argon2_verify", spy)

    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert len(spy.calls) == 1
    assert spy.calls[0][1] == user.password_hash


def test_14_missing_membership_still_calls_verify_once_with_real_hash(
    anonymous_client, db_session, monkeypatch,
):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    # No membership row on purpose.
    from app.api import auth as api_auth

    spy = _Spy(return_value=True)
    monkeypatch.setattr(api_auth, "argon2_verify", spy)

    resp = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert resp.status_code == 401
    assert len(spy.calls) == 1
    assert spy.calls[0][1] == user.password_hash


# ---------- 15. Rate limit: 429 and reset on success ----------------------


def test_15_rate_limit_429_and_reset_on_successful_login(
    anonymous_client, db_session,
):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)
    wrong = {
        "email": user.email,
        "password": "nope",
        "organization_id": str(org.id),
    }
    good = _valid_body(user, org)

    # Four wrongs — still inside the 5-attempt window.
    for _ in range(4):
        r = anonymous_client.post("/auth/login/org", json=wrong)
        assert r.status_code == 401

    # Successful login must call limiter.reset(key).
    r = anonymous_client.post("/auth/login/org", json=good)
    assert r.status_code == 200

    # Reset restored the budget: five fresh 401s, then 429 on the sixth.
    for _ in range(5):
        r = anonymous_client.post("/auth/login/org", json=wrong)
        assert r.status_code == 401
    r = anonymous_client.post("/auth/login/org", json=wrong)
    assert r.status_code == 429
    assert r.json() == {"detail": "too_many_attempts"}


# ---------- 16. V2 session now passes every business route ---------------


def test_16_v2_session_passes_v2_business_route(
    anonymous_client, db_session,
):
    """After Phase 3.6e-06E every business route runs under
    ``require_v2_tenant_scope``. A fresh V2 cookie must authenticate and
    then fall through to tenant-ownership (404 on an unknown project id in
    the caller's tenant — never 401)."""
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)

    r = anonymous_client.post("/auth/login/org", json=_valid_body(user, org))
    assert r.status_code == 200
    assert anonymous_client.cookies.get(SESSION_COOKIE)

    r = anonymous_client.delete(f"/projects/{uuid.uuid4()}")
    assert r.status_code == 404


# ---------- 17a. Legacy /auth/login regression ----------------------------


def test_17a_legacy_env_slot_login_still_works(anonymous_client):
    resp = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    assert resp.status_code == 200
    assert resp.json().get("csrf_token")
    assert anonymous_client.cookies.get(SESSION_COOKIE)


# ---------- 17b. extra="forbid": role-in-body is rejected -----------------


def test_17b_role_in_request_body_is_rejected(anonymous_client, db_session):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": user.email,
            "password": _REAL_PASSWORD,
            "organization_id": str(org.id),
            "role": "platform_super_admin",  # must be rejected
        },
    )
    assert resp.status_code == 422


# ---------- 17c. CSRF-exempt: login/org works even when a prior session
# cookie exists and no X-CSRF-Token is sent --------------------------------


def test_17c_csrf_exempt_allows_login_org_without_header(
    anonymous_client, db_session,
):
    user = _mk_user(db_session)
    org = _mk_org(db_session)
    _mk_membership(db_session, user=user, organization=org)

    # First, set a V1 session cookie via the legacy login — this makes
    # csrf_middleware require an X-CSRF-Token header on any non-exempt
    # unsafe request. If /auth/login/org were NOT in the exempt set,
    # the next POST without a header would be rejected with 403.
    r1 = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    assert r1.status_code == 200
    assert anonymous_client.cookies.get(CSRF_COOKIE)

    # Now POST /auth/login/org and explicitly blank the CSRF header to
    # defeat the TestClient's auto-attach. 200 proves the exempt path.
    r2 = anonymous_client.post(
        "/auth/login/org",
        json=_valid_body(user, org),
        headers={"X-CSRF-Token": ""},
    )
    assert r2.status_code == 200, r2.text
