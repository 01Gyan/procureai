"""T31 MVP-3 Phase 3.6c Step 3.3 — PATCH /admin/organizations/{id} tests.

Mirrors the Step 3.2 fixture conventions: ``anonymous_client`` +
``db_session`` with nested-savepoint rollback; per-test unique prefix
isolates assertions from any pre-existing seeded rows. Requires
migration 0009 (``uq_organization_name_per_kind``) applied against the
target DB.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session, _issue_session_v2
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
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-in-admin-org-update-tests")


# ---------- Factories ----------------------------------------------------


def _unique(label: str = "org") -> str:
    return f"t31c-{label}-{uuid.uuid4().hex[:10]}"


def _mk_org(
    db: Session,
    kind: OrganizationKind,
    *,
    name: str,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(kind=kind.value, name=name, status=status.value)
    db.add(org)
    db.flush()
    return org


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization]:
    user = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    db.add(user)
    platform_org = _mk_org(
        db, OrganizationKind.PLATFORM, name=f"platform-{uuid.uuid4()}",
    )
    db.flush()
    db.add(OrganizationMembership(
        user_id=user.id,
        organization_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    ))
    db.flush()
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id,
        current_org_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return user, platform_org


# ---------- 1. Successful rename ----------------------------------------


def test_1_successful_rename(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("before"))
    new_name = _unique("after")
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": new_name},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == str(org.id)
    assert body["name"] == new_name
    assert body["kind"] == "buyer"
    assert body["status"] == "active"


# ---------- 2. Name is trimmed ------------------------------------------


def test_2_name_trimmed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("t"))
    bare = _unique("new")
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}",
        json={"name": f"   {bare}   "},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == bare


# ---------- 3. Empty / whitespace-only rejected -------------------------


def test_3_empty_or_whitespace_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("w"))
    # Empty — Pydantic min_length.
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": ""},
    )
    assert r.status_code == 422
    # Whitespace-only — server-side strip re-check.
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": "   "},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "organization_name_required"


# ---------- 4. Length cap -----------------------------------------------


def test_4_length_cap(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("len"))
    # 200 chars exactly — accepted.
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": "a" * 200},
    )
    assert r.status_code == 200, r.text
    # 201 chars — rejected by Pydantic max_length.
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": "b" * 201},
    )
    assert r.status_code == 422


# ---------- 5. Extra fields rejected ------------------------------------


def test_5_extra_fields_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("x"))
    for extra in [
        {"status": "suspended"},
        {"kind": "supplier"},
        {"id": str(uuid.uuid4())},
        {"role": "platform_super_admin"},
        {"created_at": "2020-01-01T00:00:00Z"},
    ]:
        r = anonymous_client.patch(
            f"/admin/organizations/{org.id}",
            json={"name": _unique("ok"), **extra},
        )
        assert r.status_code == 422, (extra, r.text)


# ---------- 6. Buyer AND Supplier can be renamed ------------------------


def test_6_buyer_and_supplier_renamable(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    buyer = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("b"))
    supplier = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=_unique("s"),
    )
    r1 = anonymous_client.patch(
        f"/admin/organizations/{buyer.id}", json={"name": _unique("B")},
    )
    r2 = anonymous_client.patch(
        f"/admin/organizations/{supplier.id}", json={"name": _unique("S")},
    )
    assert r1.status_code == 200 and r1.json()["kind"] == "buyer"
    assert r2.status_code == 200 and r2.json()["kind"] == "supplier"


# ---------- 7. Identity preserved ---------------------------------------


def test_7_identity_preserved(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(
        db_session, OrganizationKind.BUYER, name=_unique("id"),
        status=OrganizationStatus.SUSPENDED,
    )
    before_id = str(org.id)
    before_kind = org.kind
    before_status = org.status
    before_created = org.created_at.isoformat()

    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}", json={"name": _unique("renamed")},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == before_id
    assert body["kind"] == before_kind
    assert body["status"] == before_status  # suspended stays suspended
    # Date-time serialization is deterministic by construction here.
    assert body["created_at"].startswith(before_created[:19])


# ---------- 8. Duplicate within same kind → 409 -------------------------


def test_8_duplicate_same_kind_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    taken = _unique("taken")
    _mk_org(db_session, OrganizationKind.BUYER, name=taken)
    other = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("other"))
    # Release the fixture's savepoint so the handler's internal
    # rollback on the first 409 cannot wipe the admin/org/membership
    # rows. The outer transaction still rolls back at teardown.
    db_session.commit()

    # Exact.
    r = anonymous_client.patch(
        f"/admin/organizations/{other.id}", json={"name": taken},
    )
    assert r.status_code == 409
    assert r.json() == {"detail": "organization_name_taken"}

    # Case/whitespace variant hits the same functional index.
    r = anonymous_client.patch(
        f"/admin/organizations/{other.id}",
        json={"name": f"  {taken.upper()}  "},
    )
    assert r.status_code == 409


# ---------- 9. Cross-kind name reuse allowed ----------------------------


def test_9_cross_kind_name_allowed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    shared = _unique("shared")
    _mk_org(db_session, OrganizationKind.BUYER, name=shared)
    supplier = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=_unique("s"),
    )
    r = anonymous_client.patch(
        f"/admin/organizations/{supplier.id}", json={"name": shared},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == shared


# ---------- 10. Platform UUID → generic 404 -----------------------------


def test_10_platform_uuid_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform_org = _mk_platform_admin_session(anonymous_client, db_session)
    r = anonymous_client.patch(
        f"/admin/organizations/{platform_org.id}",
        json={"name": _unique("hack")},
    )
    assert r.status_code == 404
    assert r.json() == {"detail": "organization_not_found"}


# ---------- 11. Nonexistent UUID → generic 404 --------------------------


def test_11_nonexistent_uuid_returns_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    r = anonymous_client.patch(
        f"/admin/organizations/{uuid.uuid4()}",
        json={"name": _unique("ghost")},
    )
    assert r.status_code == 404
    assert r.json() == {"detail": "organization_not_found"}


# ---------- 12. V1 legacy session rejected ------------------------------


def test_12_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    # Set both SESSION_COOKIE and CSRF_COOKIE so the CSRF middleware
    # passes and the request reaches require_platform_super_admin.
    cookie, csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    r = anonymous_client.patch(
        f"/admin/organizations/{uuid.uuid4()}",
        json={"name": _unique("v1")},
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "platform_admin_required"}


# ---------- 13. Unrelated integrity errors are NOT mapped to 409 --------


def test_13_unrelated_integrity_errors_not_409(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Prove the handler maps 409 only for the named unique index. We
    monkey-patch Session.commit to raise an IntegrityError whose
    underlying constraint is NOT ``uq_organization_name_per_kind``; the
    handler must re-raise it (not translate to 409). TestClient's
    default ``raise_server_exceptions=True`` surfaces the re-raised
    error directly to the caller — ``pytest.raises`` confirms it was
    never swallowed as a 409."""
    from unittest.mock import patch as mock_patch

    import pytest
    from sqlalchemy.exc import IntegrityError

    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("ie"))
    # Keep fixture state alive across the handler's internal rollback.
    db_session.commit()

    class _FakeDiag:
        constraint_name = "some_other_constraint"

    class _FakeOrig(Exception):
        diag = _FakeDiag()

    def _boom(self, *a, **kw):
        raise IntegrityError("stmt", {}, _FakeOrig("boom"))

    with mock_patch.object(Session, "commit", _boom):
        with pytest.raises(IntegrityError):
            anonymous_client.patch(
                f"/admin/organizations/{org.id}",
                json={"name": _unique("ok")},
            )
