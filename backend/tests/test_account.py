"""Buyer account & organization endpoints — DB-free handler unit tests.

Exercises the handler logic in ``api/read_v2.account_profile`` and
``api/write_v2.rename_own_organization`` directly with stub db / tenant
objects, so NO database is touched (runs under the unreachable sentinel
``DATABASE_URL``). The HTTP role allow-list (``_BUYER_READS`` /
``_BUYER_ORG_ADMIN``) is enforced by the shared ``require_v2_tenant_scope``
dependency, which is covered by the existing V2 endpoint suites.
"""

from __future__ import annotations

import types
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.api import read_v2, write_v2
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import MembershipRole
from app.models.user import User
from app.schemas.account import OrganizationRenameIn
from app.security.tenant_auth import TenantContext


def _org(kind: str = OrganizationKind.BUYER.value, name: str = "Acme Buyer Co") -> Organization:
    o = Organization(kind=kind, name=name, status="active")
    o.id = uuid.uuid4()
    o.created_at = datetime.now(timezone.utc)  # TimestampMixin default needs a DB
    return o


def _user(email: str = "buyer@example.com", status: str = "active") -> User:
    u = User(email=email, password_hash="x", status=status)
    u.id = uuid.uuid4()
    return u


class _FakeDB:
    """Minimal Session stand-in: get() by model, scalar() → member count."""

    def __init__(self, org: Organization | None, user: User | None, members: int = 0):
        self._org, self._user, self._members = org, user, members
        self.committed = False

    def get(self, model, _pk):
        if model is Organization:
            return self._org
        if model is User:
            return self._user
        return None

    def scalar(self, _stmt):
        return self._members

    def commit(self):
        self.committed = True

    def refresh(self, _obj):
        pass


def _tenant(org: Organization, role: str, *, user_id: uuid.UUID | None = None) -> TenantContext:
    return TenantContext(
        organization_id=org.id, organization_kind=org.kind,
        user_id=user_id if user_id is not None else uuid.uuid4(), role=role,
    )


# ---- GET /account/profile ------------------------------------------------


def test_profile_returns_account_and_org_for_buyer_po():
    org, user = _org(), _user()
    out = read_v2.account_profile(
        tenant=_tenant(org, MembershipRole.PROCUREMENT_OFFICER.value, user_id=user.id),
        db=_FakeDB(org, user, members=3),
    )
    assert out.email == user.email
    assert out.role == MembershipRole.PROCUREMENT_OFFICER.value
    assert out.status == "active"
    assert out.organization.name == "Acme Buyer Co"
    assert out.organization.member_count == 3
    assert out.organization.can_edit is False  # PO cannot rename


def test_profile_can_edit_true_only_for_owner_admin():
    org, user = _org(), _user()
    out = read_v2.account_profile(
        tenant=_tenant(org, MembershipRole.BUYER_OWNER_ADMIN.value, user_id=user.id),
        db=_FakeDB(org, user),
    )
    assert out.organization.can_edit is True


def test_profile_404_when_tenant_is_not_a_buyer_org():
    org = _org(kind=OrganizationKind.SUPPLIER.value)
    with pytest.raises(HTTPException) as exc:
        read_v2.account_profile(
            tenant=_tenant(org, MembershipRole.SUPPLIER_OWNER_ADMIN.value),
            db=_FakeDB(org, _user()),
        )
    assert exc.value.status_code == 404


def test_profile_404_when_user_record_missing():
    org = _org()
    with pytest.raises(HTTPException) as exc:
        read_v2.account_profile(
            tenant=_tenant(org, MembershipRole.PROCUREMENT_OFFICER.value),
            db=_FakeDB(org, None),
        )
    assert exc.value.status_code == 404


# ---- PATCH /account/organization -----------------------------------------


def _request():
    return types.SimpleNamespace(state=types.SimpleNamespace(request_id="rid-1"))


def test_rename_updates_name_commits_and_returns_editable(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(write_v2, "emit_audit", lambda db, **kw: calls.append(kw))
    org, db = _org(name="Old Name"), None
    db = _FakeDB(org, _user(), members=2)
    out = write_v2.rename_own_organization(
        payload=OrganizationRenameIn(name="  New Name  "), request=_request(),
        tenant=_tenant(org, MembershipRole.BUYER_OWNER_ADMIN.value), db=db,
    )
    assert org.name == "New Name"  # trimmed + persisted on the model
    assert db.committed is True
    assert out.name == "New Name" and out.can_edit is True and out.member_count == 2
    # Audited with before/after, mirroring the admin rename event.
    assert calls and calls[0]["action"] == "organization.renamed"
    assert calls[0]["metadata"] == {"before": "Old Name", "after": "New Name"}


@pytest.mark.parametrize("bad", ["", "   ", "x" * 201])
def test_rename_rejects_empty_or_overlong_name(monkeypatch, bad):
    monkeypatch.setattr(write_v2, "emit_audit", lambda db, **kw: None)
    org = _org()
    # min_length/max_length on the schema catches most; the handler re-guards
    # after trimming (whitespace-only passes min_length but is rejected here).
    if not (1 <= len(bad) <= 200):
        with pytest.raises(Exception):
            OrganizationRenameIn(name=bad)
        return
    with pytest.raises(HTTPException) as exc:
        write_v2.rename_own_organization(
            payload=OrganizationRenameIn(name=bad), request=_request(),
            tenant=_tenant(org, MembershipRole.BUYER_OWNER_ADMIN.value), db=_FakeDB(org, _user()),
        )
    assert exc.value.status_code == 422


def test_rename_404_when_tenant_is_not_a_buyer_org(monkeypatch):
    monkeypatch.setattr(write_v2, "emit_audit", lambda db, **kw: None)
    org = _org(kind=OrganizationKind.SUPPLIER.value)
    with pytest.raises(HTTPException) as exc:
        write_v2.rename_own_organization(
            payload=OrganizationRenameIn(name="Nope"), request=_request(),
            tenant=_tenant(org, MembershipRole.BUYER_OWNER_ADMIN.value), db=_FakeDB(org, _user()),
        )
    assert exc.value.status_code == 404
