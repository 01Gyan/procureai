"""T31 MVP-3 Phase 3.6e Step 4 — V2 tenant-aware write endpoint tests.

Covers the three endpoints migrated in ``app/api/write_v2.py``:

* ``POST /projects``   — organization_id stamped from TenantContext.
* ``POST /documents``  — organization_id from parent project, uploader
                         from TenantContext; cross-tenant upload → 403.
* ``POST /suppliers``  — organization_id stamped from TenantContext
                         (A8 buyer-owned vendor master).

Every test uses ``_issue_session_v2`` directly so a user, org and
membership can be minted inline — no reliance on the V2 login endpoint.
V1 rejection is covered by posting a V1 cookie and asserting 401.
"""

from __future__ import annotations

import io
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    _issue_session,
    _issue_session_v2,
)
from app.models.document import Document, DocumentType
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.project import Project
from app.models.supplier import Supplier
from app.models.user import User, UserStatus
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-in-write-v2-tests")


def _mk_buyer_org(db: Session) -> Organization:
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"buyer-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_supplier_org(db: Session) -> Organization:
    org = Organization(
        kind=OrganizationKind.SUPPLIER.value,
        name=f"supplier-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_user_with_membership(
    db: Session, org: Organization, role: MembershipRole,
) -> User:
    user = User(
        email=f"u-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
        status=UserStatus.ACTIVE.value,
    )
    db.add(user)
    db.flush()
    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=role.value,
    ))
    db.flush()
    return user


def _mint_v2(client: TestClient, user: User, org: Organization, role: MembershipRole) -> None:
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id,
        current_org_id=org.id,
        role=role.value,
        username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


def _mint_v1(client: TestClient, username: str = "legacy") -> None:
    cookie, csrf, _iat = _issue_session(_SECRET, username)
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


# ---------- POST /projects --------------------------------------------------


def test_create_project_v2_stamps_tenant_org(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    org = _mk_buyer_org(db_session)
    user = _mk_user_with_membership(
        db_session, org, MembershipRole.PROCUREMENT_OFFICER,
    )
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)

    resp = anonymous_client.post(
        "/projects", json={"name": "Tender A", "status": "draft"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    db_row = db_session.get(Project, uuid.UUID(body["id"]))
    assert db_row is not None
    assert db_row.organization_id == org.id


def test_create_project_v2_rejects_v1_session(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mint_v1(anonymous_client)
    resp = anonymous_client.post(
        "/projects", json={"name": "Tender B", "status": "draft"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "authentication_required"


def test_create_project_v2_rejects_supplier_role(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    sup_org = _mk_supplier_org(db_session)
    user = _mk_user_with_membership(
        db_session, sup_org, MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    _mint_v2(anonymous_client, user, sup_org, MembershipRole.SUPPLIER_OWNER_ADMIN)

    resp = anonymous_client.post(
        "/projects", json={"name": "Supplier tries", "status": "draft"},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "forbidden"


# ---------- POST /documents -------------------------------------------------


def test_upload_document_v2_stamps_both_orgs(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    org = _mk_buyer_org(db_session)
    user = _mk_user_with_membership(
        db_session, org, MembershipRole.BUYER_OWNER_ADMIN,
    )
    project = Project(
        name="P1", status="draft", organization_id=org.id,
    )
    db_session.add(project)
    db_session.flush()
    _mint_v2(anonymous_client, user, org, MembershipRole.BUYER_OWNER_ADMIN)

    resp = anonymous_client.post(
        "/documents",
        data={"project_id": str(project.id), "type": DocumentType.BOQ.value},
        files={"file": ("boq.pdf", io.BytesIO(b"%PDF-1.4\n%fake"), "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    db_row = db_session.get(Document, uuid.UUID(body["id"]))
    assert db_row is not None
    assert db_row.organization_id == org.id
    assert db_row.uploader_organization_id == org.id


def test_upload_document_v2_rejects_cross_tenant_project(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Buyer A cannot upload into Buyer B's project — generic 403."""
    org_a = _mk_buyer_org(db_session)
    org_b = _mk_buyer_org(db_session)
    user_a = _mk_user_with_membership(
        db_session, org_a, MembershipRole.PROCUREMENT_OFFICER,
    )
    project_b = Project(name="B-proj", status="draft", organization_id=org_b.id)
    db_session.add(project_b)
    db_session.flush()
    _mint_v2(anonymous_client, user_a, org_a, MembershipRole.PROCUREMENT_OFFICER)

    resp = anonymous_client.post(
        "/documents",
        data={"project_id": str(project_b.id), "type": DocumentType.BOQ.value},
        files={"file": ("boq.pdf", io.BytesIO(b"%PDF-1.4\n%fake"), "application/pdf")},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "forbidden"


def test_upload_document_v2_rejects_v1(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    org = _mk_buyer_org(db_session)
    project = Project(name="P2", status="draft", organization_id=org.id)
    db_session.add(project)
    db_session.flush()
    _mint_v1(anonymous_client)

    resp = anonymous_client.post(
        "/documents",
        data={"project_id": str(project.id), "type": DocumentType.BOQ.value},
        files={"file": ("boq.pdf", io.BytesIO(b"%PDF-1.4\n%fake"), "application/pdf")},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "authentication_required"


# ---------- POST /suppliers -------------------------------------------------


def test_create_supplier_v2_stamps_buyer_org(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    org = _mk_buyer_org(db_session)
    user = _mk_user_with_membership(
        db_session, org, MembershipRole.BUYER_OWNER_ADMIN,
    )
    _mint_v2(anonymous_client, user, org, MembershipRole.BUYER_OWNER_ADMIN)

    name = f"ACME-{uuid.uuid4()}"
    resp = anonymous_client.post(
        "/suppliers", json={"name": name, "contact": "sales@acme.test"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    db_row = db_session.get(Supplier, uuid.UUID(body["id"]))
    assert db_row is not None
    assert db_row.organization_id == org.id
    assert db_row.name == name


def test_create_supplier_v2_duplicate_name_409(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    org = _mk_buyer_org(db_session)
    user = _mk_user_with_membership(
        db_session, org, MembershipRole.PROCUREMENT_OFFICER,
    )
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)

    name = f"Dup-{uuid.uuid4()}"
    first = anonymous_client.post("/suppliers", json={"name": name, "contact": None})
    assert first.status_code == 201
    second = anonymous_client.post("/suppliers", json={"name": name, "contact": None})
    assert second.status_code == 409


def test_create_supplier_v2_rejects_v1_session(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mint_v1(anonymous_client)
    resp = anonymous_client.post(
        "/suppliers", json={"name": f"V1-{uuid.uuid4()}", "contact": None},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "authentication_required"


# ---------- Phase 3.6e-06E — V1 mutation migration ---------------------------
#
# One cross-tenant and one supplier-role rejection per endpoint category.
# Response-shape and business-logic coverage stays in the legacy suites
# (task8_integration, matching, anomaly, speccheck, documents).

_FAKE_UUID = "00000000-0000-0000-0000-000000000000"

# (method, path-template, json-body, allowed-role)
_MUTATION_MATRIX = [
    ("put",    "/projects/{pid}",                      {"name": "x", "description": None, "status": "draft"}, MembershipRole.PROCUREMENT_OFFICER),
    ("delete", "/projects/{pid}",                      None,                                                   MembershipRole.PROCUREMENT_OFFICER),
    ("post",   "/projects/{pid}/matches/suggest",      {},                                                     MembershipRole.PROCUREMENT_OFFICER),
    ("post",   "/projects/{pid}/speccheck/run",        {},                                                     MembershipRole.PROCUREMENT_OFFICER),
    ("post",   "/projects/{pid}/anomalies/scan",       {},                                                     MembershipRole.PROCUREMENT_OFFICER),
]


@pytest.mark.parametrize("method,path_tpl,body,_role", _MUTATION_MATRIX)
def test_v2_mutations_reject_v1_session(
    anonymous_client: TestClient, db_session: Session,
    method, path_tpl, body, _role,
) -> None:
    _mint_v1(anonymous_client)
    url = path_tpl.format(pid=_FAKE_UUID)
    resp = getattr(anonymous_client, method)(url, json=body) if body is not None \
        else getattr(anonymous_client, method)(url)
    assert resp.status_code == 401, resp.text
    assert resp.json()["detail"] == "authentication_required"


@pytest.mark.parametrize("method,path_tpl,body,_role", _MUTATION_MATRIX)
def test_v2_mutations_reject_supplier_role(
    anonymous_client: TestClient, db_session: Session,
    method, path_tpl, body, _role,
) -> None:
    sup_org = _mk_supplier_org(db_session)
    user = _mk_user_with_membership(
        db_session, sup_org, MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    _mint_v2(anonymous_client, user, sup_org, MembershipRole.SUPPLIER_OWNER_ADMIN)
    url = path_tpl.format(pid=_FAKE_UUID)
    resp = getattr(anonymous_client, method)(url, json=body) if body is not None \
        else getattr(anonymous_client, method)(url)
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "forbidden"


@pytest.mark.parametrize("method,path_tpl,body,role", _MUTATION_MATRIX)
def test_v2_mutations_cross_tenant_project_404(
    anonymous_client: TestClient, db_session: Session,
    method, path_tpl, body, role,
) -> None:
    """Buyer A acting on Buyer B's project id → opaque 404."""
    org_a = _mk_buyer_org(db_session)
    org_b = _mk_buyer_org(db_session)
    user_a = _mk_user_with_membership(db_session, org_a, role)
    project_b = Project(name="B-proj", status="draft", organization_id=org_b.id)
    db_session.add(project_b)
    db_session.flush()
    _mint_v2(anonymous_client, user_a, org_a, role)

    url = path_tpl.format(pid=str(project_b.id))
    resp = getattr(anonymous_client, method)(url, json=body) if body is not None \
        else getattr(anonymous_client, method)(url)
    assert resp.status_code == 404, resp.text
