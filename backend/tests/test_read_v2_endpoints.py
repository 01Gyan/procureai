"""V2 read-endpoint contract tests (Phase 3.6e-06C).

Covers: V2 access, V1 rejection, cross-tenant isolation (tenant B
cannot see tenant A's data) and role restrictions (supplier + platform
roles are refused on buyer read endpoints).
"""

from __future__ import annotations

import os
import uuid
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.main import app
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.project import Project, ProjectStatus
from app.models.supplier import Supplier
from app.models.supplier_engagement import AccessStatus, ProjectSupplierAccess
from app.models.user import User, UserStatus
from app.security.passwords import hash_password

# Share the conftest's CSRF-attaching TestClient so unsafe methods stay
# consistent with the rest of the suite; read endpoints are GETs so no
# CSRF is actually needed here, but one import keeps the pattern.
from tests.conftest import _CsrfTestClient  # type: ignore[attr-defined]


def _mint_v2_client(
    db_session: Session,
    *,
    org_kind: str,
    role: MembershipRole,
    org_name: str | None = None,
) -> tuple[TestClient, Organization, User]:
    """Seed a fresh org+user+membership and return a V2-authed client."""
    org = Organization(
        kind=org_kind,
        name=org_name or f"{org_kind}-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    user = User(
        email=f"{org_kind}-{uuid.uuid4()}@example.com",
        password_hash=hash_password("unused-in-test"),
        status=UserStatus.ACTIVE.value,
    )
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=role.value,
    ))
    db_session.flush()
    cookie, csrf, _iat = _issue_session_v2(
        os.environ["PROCUREAI_SESSION_SECRET"],
        user_id=user.id,
        current_org_id=org.id,
        role=role.value,
        username=user.email,
    )
    c = _CsrfTestClient(app)
    c.cookies.set(SESSION_COOKIE, cookie)
    c.cookies.set(CSRF_COOKIE, csrf)
    return c, org, user


@pytest.fixture
def buyer_a(anonymous_client, db_session) -> Iterator[tuple[TestClient, Organization, User]]:
    # anonymous_client installs the get_db override so handlers see
    # rows written through db_session (SAVEPOINT-scoped).
    c, org, user = _mint_v2_client(
        db_session, org_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.PROCUREMENT_OFFICER, org_name="Buyer A",
    )
    with c:
        yield c, org, user


@pytest.fixture
def buyer_b(anonymous_client, db_session) -> Iterator[tuple[TestClient, Organization, User]]:
    c, org, user = _mint_v2_client(
        db_session, org_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.PROCUREMENT_OFFICER, org_name="Buyer B",
    )
    with c:
        yield c, org, user


# ---- V2 access ------------------------------------------------------------


def test_list_projects_v2_returns_only_callers_tenant(db_session, buyer_a, buyer_b):
    ca, org_a, _ = buyer_a
    cb, org_b, _ = buyer_b
    p_a = Project(name="A1", status=ProjectStatus.DRAFT.value, organization_id=org_a.id)
    p_b = Project(name="B1", status=ProjectStatus.DRAFT.value, organization_id=org_b.id)
    db_session.add_all([p_a, p_b]); db_session.flush()

    r = ca.get("/projects")
    assert r.status_code == 200
    names = [row["name"] for row in r.json()]
    assert "A1" in names and "B1" not in names


def test_list_suppliers_v2_returns_only_callers_tenant(db_session, buyer_a, buyer_b):
    ca, org_a, _ = buyer_a
    cb, org_b, _ = buyer_b
    db_session.add_all([
        Supplier(name="A-Sup-1", organization_id=org_a.id),
        Supplier(name="B-Sup-1", organization_id=org_b.id),
    ])
    db_session.flush()

    names_a = {r["name"] for r in ca.get("/suppliers").json()}
    names_b = {r["name"] for r in cb.get("/suppliers").json()}
    assert "A-Sup-1" in names_a and "B-Sup-1" not in names_a
    assert "B-Sup-1" in names_b and "A-Sup-1" not in names_b


def test_list_project_documents_v2_cross_tenant_returns_404(db_session, buyer_a, buyer_b):
    ca, org_a, _ = buyer_a
    cb, _, _ = buyer_b
    p_a = Project(name="A-only", status=ProjectStatus.DRAFT.value, organization_id=org_a.id)
    db_session.add(p_a); db_session.flush()

    # Owner sees the (empty) list.
    r_owner = ca.get(f"/projects/{p_a.id}/documents")
    assert r_owner.status_code == 200
    assert r_owner.json() == []

    # Other buyer: 404 (opaque — must NOT be 403 / must NOT confirm existence).
    r_other = cb.get(f"/projects/{p_a.id}/documents")
    assert r_other.status_code == 404
    assert "not found" in r_other.json()["detail"].lower()


# ---- V1 rejection ---------------------------------------------------------


def test_v1_session_cannot_read_projects(client):
    """A V1 session (``client`` fixture) must no longer pass the V2 gate."""
    r = client.get("/projects")
    assert r.status_code == 401
    assert r.json()["detail"] == "authentication_required"


def test_v1_session_cannot_read_suppliers(client):
    r = client.get("/suppliers")
    assert r.status_code == 401


def test_v1_session_cannot_read_project_documents(client):
    r = client.get(f"/projects/{uuid.uuid4()}/documents")
    assert r.status_code == 401


def test_anonymous_cannot_read_projects(anonymous_client):
    r = anonymous_client.get("/projects")
    assert r.status_code == 401


# ---- Role restrictions ----------------------------------------------------


def test_supplier_role_rejected_on_buyer_reads(anonymous_client, db_session):
    c, _, _ = _mint_v2_client(
        db_session, org_kind=OrganizationKind.SUPPLIER.value,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    with c:
        assert c.get("/projects").status_code == 403
        assert c.get("/suppliers").status_code == 403
        assert c.get(f"/projects/{uuid.uuid4()}/documents").status_code == 403


def test_platform_super_admin_rejected_on_buyer_reads(anonymous_client, db_session):
    c, _, _ = _mint_v2_client(
        db_session, org_kind=OrganizationKind.PLATFORM.value,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    with c:
        assert c.get("/projects").status_code == 403
        assert c.get("/suppliers").status_code == 403


# ---- Supplier dropdown reconciliation (empty-dropdown bug) --------------


def _supplier_org(db_session, *, name: str) -> Organization:
    org = Organization(
        kind=OrganizationKind.SUPPLIER.value, name=name,
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    return org


def _invite(
    db_session, *, project: Project, buyer_org: Organization,
    supplier_org: Organization, status: str = AccessStatus.ACCEPTED.value,
) -> ProjectSupplierAccess:
    a = ProjectSupplierAccess(
        project_id=project.id, buyer_organization_id=buyer_org.id,
        supplier_organization_id=supplier_org.id, status=status,
    )
    db_session.add(a); db_session.flush()
    return a


def test_list_suppliers_surfaces_engaged_supplier_organizations(db_session, buyer_a):
    """The reported bug: a supplier invited via Supplier Collaboration who
    has ACCEPTED (and uploaded a quotation) must appear in the buyer's
    vendor-master dropdown so the buyer can link their quotation. Before
    the fix the dropdown returned an empty list and the quotation could
    not be linked to the real submitting supplier."""
    ca, org_a, _ = buyer_a
    project = Project(name="Bridge contract", status=ProjectStatus.DRAFT.value,
                      organization_id=org_a.id)
    db_session.add(project); db_session.flush()
    s1_org = _supplier_org(db_session, name="S1 Fabricators Pvt Ltd")
    s2_org = _supplier_org(db_session, name="S2 Steelworks LLC")
    # S1 accepted, S2 submitted — both are "engaged" and should materialise.
    _invite(db_session, project=project, buyer_org=org_a, supplier_org=s1_org,
            status=AccessStatus.ACCEPTED.value)
    _invite(db_session, project=project, buyer_org=org_a, supplier_org=s2_org,
            status=AccessStatus.SUBMITTED.value)

    # Buyer's dropdown: pre-fix this would be [] because no Supplier row
    # exists under org_a.
    resp = ca.get("/suppliers")
    assert resp.status_code == 200
    names = {r["name"] for r in resp.json()}
    assert "S1 Fabricators Pvt Ltd" in names
    assert "S2 Steelworks LLC" in names


def test_list_suppliers_leaves_invited_and_declined_out(db_session, buyer_a):
    """Only ACCEPTED / SUBMITTED invitations should materialise — a
    supplier still at INVITED hasn't engaged, a DECLINED one explicitly
    opted out, and a WITHDRAWN one was retracted."""
    ca, org_a, _ = buyer_a
    project = Project(name="Noise guard", status=ProjectStatus.DRAFT.value,
                      organization_id=org_a.id)
    db_session.add(project); db_session.flush()
    for status_name in ("invited", "declined", "withdrawn"):
        org = _supplier_org(db_session, name=f"Only-{status_name}-{uuid.uuid4().hex[:6]}")
        _invite(db_session, project=project, buyer_org=org_a, supplier_org=org,
                status=status_name)

    names = {r["name"] for r in ca.get("/suppliers").json()}
    assert not any(n.startswith("Only-") for n in names)


def test_list_suppliers_links_psa_supplier_id_so_quote_items_can_attribute_lines(
    db_session, buyer_a,
):
    """After reconciliation, the ``ProjectSupplierAccess.supplier_id``
    column points at the newly-materialised vendor-master row. This is
    the field the buyer's workflow uses to attribute parsed quote lines
    without manual intervention."""
    ca, org_a, _ = buyer_a
    project = Project(name="Foundation BOQ", status=ProjectStatus.DRAFT.value,
                      organization_id=org_a.id)
    db_session.add(project); db_session.flush()
    s_org = _supplier_org(db_session, name="Pier Fabricators Co")
    access = _invite(db_session, project=project, buyer_org=org_a,
                     supplier_org=s_org, status=AccessStatus.ACCEPTED.value)
    assert access.supplier_id is None  # starts unlinked

    ca.get("/suppliers")  # trigger reconciliation
    db_session.refresh(access)
    assert access.supplier_id is not None
    materialised = db_session.get(Supplier, access.supplier_id)
    assert materialised is not None
    assert materialised.name == "Pier Fabricators Co"
    assert materialised.organization_id == org_a.id


def test_list_suppliers_is_idempotent_across_repeated_calls(db_session, buyer_a):
    """Re-viewing the dropdown must not create a second row or change the
    linkage once the vendor-master row exists."""
    ca, org_a, _ = buyer_a
    project = Project(name="Repeat view", status=ProjectStatus.DRAFT.value,
                      organization_id=org_a.id)
    db_session.add(project); db_session.flush()
    s_org = _supplier_org(db_session, name="Roll Mill GmbH")
    _invite(db_session, project=project, buyer_org=org_a, supplier_org=s_org,
            status=AccessStatus.SUBMITTED.value)

    first = ca.get("/suppliers").json()
    second = ca.get("/suppliers").json()
    assert first == second
    # Still one Supplier row for this buyer with that name — no duplicate.
    rows = db_session.query(Supplier).filter(
        Supplier.organization_id == org_a.id,
        Supplier.name == "Roll Mill GmbH",
    ).all()
    assert len(rows) == 1


def test_list_suppliers_reuses_existing_buyer_owned_supplier_row(db_session, buyer_a):
    """If the buyer had already added the supplier to their vendor master
    manually (same name, same buyer owner), reconciliation must adopt
    that row instead of trying to create a duplicate — avoiding a
    uq_supplier_name violation."""
    ca, org_a, _ = buyer_a
    pre_existing = Supplier(name="Already Known Supplier Co", organization_id=org_a.id)
    db_session.add(pre_existing); db_session.flush()
    project = Project(name="Reuse test", status=ProjectStatus.DRAFT.value,
                      organization_id=org_a.id)
    db_session.add(project); db_session.flush()
    s_org = _supplier_org(db_session, name="Already Known Supplier Co")
    access = _invite(db_session, project=project, buyer_org=org_a,
                     supplier_org=s_org, status=AccessStatus.ACCEPTED.value)

    ca.get("/suppliers")
    db_session.refresh(access)
    assert access.supplier_id == pre_existing.id


def test_list_suppliers_cross_tenant_isolation_preserved_during_reconciliation(
    db_session, buyer_a, buyer_b,
):
    """Buyer A's reconciliation must not leak suppliers invited by buyer B
    into buyer A's dropdown, and vice versa."""
    ca, org_a, _ = buyer_a
    cb, org_b, _ = buyer_b
    proj_b = Project(name="B's project", status=ProjectStatus.DRAFT.value,
                     organization_id=org_b.id)
    db_session.add(proj_b); db_session.flush()
    s_org = _supplier_org(db_session, name="Only-B-Should-See-Me Co")
    _invite(db_session, project=proj_b, buyer_org=org_b, supplier_org=s_org,
            status=AccessStatus.ACCEPTED.value)

    names_a = {r["name"] for r in ca.get("/suppliers").json()}
    names_b = {r["name"] for r in cb.get("/suppliers").json()}
    assert "Only-B-Should-See-Me Co" not in names_a
    assert "Only-B-Should-See-Me Co" in names_b


def test_buyer_approver_can_read(anonymous_client, db_session):
    """The approval role still needs read access."""
    c, org, _ = _mint_v2_client(
        db_session, org_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.BUYER_APPROVER,
    )
    db_session.add(Project(
        name="Approver read", status=ProjectStatus.DRAFT.value,
        organization_id=org.id,
    ))
    db_session.flush()
    with c:
        r = c.get("/projects")
        assert r.status_code == 200
        assert any(p["name"] == "Approver read" for p in r.json())


# ---- Response-shape preservation -----------------------------------------


def test_project_list_response_shape_unchanged(db_session, buyer_a):
    ca, org_a, _ = buyer_a
    db_session.add(Project(
        name="shape-check", status=ProjectStatus.DRAFT.value,
        organization_id=org_a.id,
    ))
    db_session.flush()
    row = ca.get("/projects").json()[0]
    # ProjectRead's documented keys — same as before this migration.
    assert {"id", "name", "description", "status", "created_at", "updated_at"} <= set(row)


# ---- 06D: ProjectDetail reads -------------------------------------------


# 10 project-scoped GETs migrated in 3.6e-06D. Each must enforce the same
# tenant filter + role allow-list. Parametrise rather than repeating.
_PROJECT_DETAIL_PATHS = [
    "boq-items",
    "quote-items",
    "bidlevel",
    "matches",
    "compliance-checks",
    "reviews",
    "anomaly-flags",
    "riskgraph",
    "decisions/scores",
]


@pytest.mark.parametrize("suffix", _PROJECT_DETAIL_PATHS)
def test_project_detail_cross_tenant_returns_404(db_session, buyer_a, buyer_b, suffix):
    ca, org_a, _ = buyer_a
    cb, _, _ = buyer_b
    p_a = Project(name="A-only-06D", status=ProjectStatus.DRAFT.value,
                  organization_id=org_a.id)
    db_session.add(p_a); db_session.flush()

    # Owner call returns something that isn't 404.
    r_owner = ca.get(f"/projects/{p_a.id}/{suffix}")
    assert r_owner.status_code != 404, (suffix, r_owner.status_code, r_owner.text)

    # Other tenant: opaque 404 — never 403, never 200, never leak existence.
    r_other = cb.get(f"/projects/{p_a.id}/{suffix}")
    assert r_other.status_code == 404, (suffix, r_other.status_code, r_other.text)
    assert "not found" in r_other.json()["detail"].lower()


@pytest.mark.parametrize("suffix", _PROJECT_DETAIL_PATHS)
def test_project_detail_v1_session_cannot_read(client, suffix):
    r = client.get(f"/projects/{uuid.uuid4()}/{suffix}")
    assert r.status_code == 401, (suffix, r.status_code)


@pytest.mark.parametrize("suffix", _PROJECT_DETAIL_PATHS)
def test_project_detail_supplier_role_rejected(anonymous_client, db_session, suffix):
    c, _, _ = _mint_v2_client(
        db_session, org_kind=OrganizationKind.SUPPLIER.value,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    with c:
        r = c.get(f"/projects/{uuid.uuid4()}/{suffix}")
        assert r.status_code == 403, (suffix, r.status_code)


def test_document_content_cross_tenant_returns_404(db_session, buyer_a, buyer_b):
    """The /documents/{doc_id}/content endpoint carries its own path-traversal
    and project-ownership guards — tenant isolation layered on top is what
    06D adds."""
    from app.models.document import Document
    ca, org_a, _ = buyer_a
    cb, _, _ = buyer_b
    p_a = Project(name="A-doc-06D", status=ProjectStatus.DRAFT.value,
                  organization_id=org_a.id)
    db_session.add(p_a); db_session.flush()
    doc = Document(
        project_id=p_a.id, type="boq", filename="x.pdf",
        storage_ref="irrelevant", parse_status="parsed",
    )
    db_session.add(doc); db_session.flush()

    # Other tenant: opaque 404 (no 403, no leak).
    r = cb.get(f"/projects/{p_a.id}/documents/{doc.id}/content")
    assert r.status_code == 404
    assert "not found" in r.json()["detail"].lower()
