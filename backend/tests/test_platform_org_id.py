"""T31 MVP-3 Phase 3.6a — GET /auth/platform-org-id integration tests.

Exercises the public endpoint through the shared ``anonymous_client``
fixture (nested-savepoint DB session — every write rolls back). The
endpoint must:

* Return only the UUID when exactly one Platform organization exists.
* Collapse zero / multi-match to the SAME generic 503 so a caller
  cannot enumerate the state.
* Ignore Buyer / Supplier rows entirely.
* Throttle after 30 calls in a minute, per client IP.
* Need no session cookie.
"""

from __future__ import annotations

import uuid
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User


@pytest.fixture(autouse=True)
def _hide_pre_seeded_platform_rows(db_session: Session) -> Iterator[None]:
    """Hide the Phase 3.5 pre-seeded Platform org / admin user / membership
    inside the test's nested SAVEPOINT so each test sees the clean-slate
    Platform state it was written against.

    All deletes run against the ``db_session`` fixture's transaction and
    are rolled back in its teardown — the real committed rows in
    ``procureai_t31_dryrun`` are never modified. Only platform-scoped rows
    are touched; Buyer / Supplier organizations, users and memberships are
    left intact. ``app_user`` rows are removed only when their sole
    membership is the pre-seeded platform-super-admin link, so unrelated
    multi-tenant users are never dropped.
    """
    admin_user_ids = list(db_session.scalars(
        select(OrganizationMembership.user_id)
        .join(
            Organization,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(Organization.kind == OrganizationKind.PLATFORM.value)
        .where(
            OrganizationMembership.role
            == MembershipRole.PLATFORM_SUPER_ADMIN.value
        )
    ).all())

    # 1. Drop the platform-super-admin memberships explicitly.
    db_session.execute(
        delete(OrganizationMembership)
        .where(
            OrganizationMembership.role
            == MembershipRole.PLATFORM_SUPER_ADMIN.value
        )
        .where(
            OrganizationMembership.organization_id.in_(
                select(Organization.id).where(
                    Organization.kind == OrganizationKind.PLATFORM.value
                )
            )
        )
    )
    db_session.flush()

    # 2. Drop the admin user only when it has NO other memberships left.
    for uid in admin_user_ids:
        remaining = db_session.scalar(
            select(OrganizationMembership)
            .where(OrganizationMembership.user_id == uid)
            .limit(1)
        )
        if remaining is None:
            db_session.execute(delete(User).where(User.id == uid))
    db_session.flush()

    # 3. Drop the platform organizations themselves (CASCADE handles any
    #    stragglers but step 1 already took the known ones).
    db_session.execute(
        delete(Organization).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    )
    db_session.flush()
    yield


@pytest.fixture(autouse=True)
def _reset_platform_org_id_rate_limiter() -> Iterator[None]:
    """Clear the module-level limiter between tests so one test's
    attempts don't throttle the next."""
    from app.api.auth import _PLATFORM_ORG_ID_LIMITER

    _PLATFORM_ORG_ID_LIMITER._state.clear()
    _PLATFORM_ORG_ID_LIMITER._last_sweep = (
        _PLATFORM_ORG_ID_LIMITER._now() - _PLATFORM_ORG_ID_LIMITER._sweep_cooldown
    )
    yield
    _PLATFORM_ORG_ID_LIMITER._state.clear()


# ---------- Factories ------------------------------------------------------


def _mk_org(
    db: Session,
    *,
    kind: OrganizationKind,
    name: str | None = None,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(
        kind=kind.value,
        name=name or f"{kind.value}-{uuid.uuid4()}",
        status=status.value,
    )
    db.add(org)
    db.flush()
    return org


# ---------- 1. Exactly one platform organization --------------------------


def test_1_single_platform_org_returns_its_uuid(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    platform = _mk_org(db_session, kind=OrganizationKind.PLATFORM)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"organization_id": str(platform.id)}


# ---------- 2. Zero platform orgs ------------------------------------------


def test_2_no_platform_org_returns_503(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    # Any orgs that exist at all are non-platform.
    _mk_org(db_session, kind=OrganizationKind.BUYER)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "platform_organization_unavailable"}


# ---------- 3. Multiple platform orgs — never arbitrary pick --------------


def test_3_multiple_platform_orgs_returns_503_without_selecting(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    a = _mk_org(db_session, kind=OrganizationKind.PLATFORM)
    b = _mk_org(db_session, kind=OrganizationKind.PLATFORM)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "platform_organization_unavailable"}
    # The response body must carry no UUID — proves no arbitrary pick.
    body_text = resp.text
    assert str(a.id) not in body_text
    assert str(b.id) not in body_text


# ---------- 4. Buyer org is not returned ----------------------------------


def test_4_buyer_organization_is_not_returned(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    buyer = _mk_org(db_session, kind=OrganizationKind.BUYER)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 503
    assert str(buyer.id) not in resp.text


# ---------- 5. Supplier org is not returned -------------------------------


def test_5_supplier_organization_is_not_returned(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    supplier = _mk_org(db_session, kind=OrganizationKind.SUPPLIER)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 503
    assert str(supplier.id) not in resp.text


# ---------- 6. Mixed tenants — only the platform UUID is returned --------


def test_6_mixed_orgs_only_platform_returned(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    platform = _mk_org(db_session, kind=OrganizationKind.PLATFORM)
    buyer = _mk_org(db_session, kind=OrganizationKind.BUYER)
    supplier = _mk_org(db_session, kind=OrganizationKind.SUPPLIER)

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {"organization_id": str(platform.id)}
    # Defence-in-depth — no buyer / supplier identifier can appear.
    assert str(buyer.id) not in resp.text
    assert str(supplier.id) not in resp.text


# ---------- 7. Rate limiting enforced -------------------------------------


def test_7_rate_limit_after_30_calls(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_org(db_session, kind=OrganizationKind.PLATFORM)

    # First 30 calls in the window succeed.
    for i in range(30):
        resp = anonymous_client.get("/auth/platform-org-id")
        assert resp.status_code == 200, f"call {i + 1}: {resp.status_code} {resp.text}"

    # 31st call is throttled.
    resp = anonymous_client.get("/auth/platform-org-id")
    assert resp.status_code == 429
    assert resp.json() == {"detail": "too_many_attempts"}


# ---------- 8. Response contains no extra data ---------------------------


def test_8_response_body_has_only_organization_id(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    platform = _mk_org(db_session, kind=OrganizationKind.PLATFORM,
                       name="ProcureAI Platform Confidential")

    resp = anonymous_client.get("/auth/platform-org-id")

    assert resp.status_code == 200
    body = resp.json()
    # Exactly one key — no leak of name, kind, status, created_at, etc.
    assert set(body.keys()) == {"organization_id"}
    assert body["organization_id"] == str(platform.id)
    # The confidential name must not leak via the raw body either.
    assert "ProcureAI Platform Confidential" not in resp.text
    assert "platform" not in resp.text  # no 'kind' field leaked
    assert "active" not in resp.text    # no 'status' field leaked


# ---------- 9. Works without an authenticated session --------------------


def test_9_endpoint_is_public_no_session_required(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_org(db_session, kind=OrganizationKind.PLATFORM)
    # anonymous_client has no procureai_session cookie by construction.
    assert "procureai_session" not in anonymous_client.cookies

    resp = anonymous_client.get("/auth/platform-org-id")

    # 200 proves the route is reachable without a session; a hidden
    # auth dep would surface here as a 401/403.
    assert resp.status_code == 200
    assert resp.status_code not in (401, 403)
