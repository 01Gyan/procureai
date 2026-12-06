"""§13 Procurement Report endpoint tests.

The report composes the existing evaluation endpoints, so these tests focus on
the composition guarantees the brief calls out: reconciliation with the source
endpoints, ranking that keeps mandatory disqualification separate from the
weighted score, honest treatment of unknown/missing data, currency/basis
restrictions, tenant isolation, role gating, deterministic output, and the
automated-vs-human distinction.

Data is seeded via the shared ``_build_scenario`` helper against the
SAVEPOINT-nested session (rolled back per test). No migration, no commit.
"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User, UserStatus
from tests.conftest import _CsrfTestClient, _v2_fixture_password_hash
from tests.test_task8_integration import _build_scenario, _review_body

from app.main import app


def _session_client(db, *, kind: str, role: MembershipRole) -> _CsrfTestClient:
    """Mint a V2 session client for an arbitrary org kind + role."""
    org = Organization(kind=kind, name=f"rep-{uuid.uuid4()}",
                        status=OrganizationStatus.ACTIVE.value)
    db.add(org); db.flush()
    user = User(email=f"rep-{uuid.uuid4()}@example.com",
                password_hash=_v2_fixture_password_hash(),
                status=UserStatus.ACTIVE.value)
    db.add(user); db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=role.value))
    db.flush()
    cookie, csrf, _ = _issue_session_v2(
        os.environ["PROCUREAI_SESSION_SECRET"],
        user_id=user.id, current_org_id=org.id, role=role.value, username="rep",
    )
    c = _CsrfTestClient(app)
    c.cookies.set(SESSION_COOKIE, cookie)
    c.cookies.set(CSRF_COOKIE, csrf)
    c.org_id = org.id  # type: ignore[attr-defined]
    return c


def _report(client, project_id) -> dict:
    resp = client.get(f"/projects/{project_id}/report")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---- Reconciliation ------------------------------------------------------


def test_report_reconciles_with_source_endpoints(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2)
    pid = str(s["project"].id)
    r = _report(v2_buyer_client, pid)

    scores = v2_buyer_client.get(f"/projects/{pid}/decisions/scores").json()
    checks = v2_buyer_client.get(f"/projects/{pid}/compliance-checks").json()
    matches = v2_buyer_client.get(f"/projects/{pid}/matches").json()

    # Embedded payloads are byte-identical to their own endpoints.
    assert r["scores"] == scores
    assert r["compliance"]["checks"] == checks["checks"]
    assert r["matches"]["matches"] == matches["matches"]
    # Overview counts reconcile with the embedded data.
    assert r["overview"]["supplier_count"] == len(scores["suppliers"])
    assert r["overview"]["compliance_check_count"] == len(checks["checks"])
    assert r["overview"]["match_count"] == len(matches["matches"])


# ---- Multiple suppliers + ranking ----------------------------------------


def test_multiple_suppliers_ranked_by_weighted_score(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2,
        unit_prices=[Decimal("100"), Decimal("200")],
    )
    r = _report(v2_buyer_client, str(s["project"].id))
    ranked = [row for row in r["ranking"] if row["rank"] is not None]
    assert len(ranked) == 2
    ranked.sort(key=lambda x: x["rank"])
    assert ranked[0]["rank"] == 1 and ranked[1]["rank"] == 2
    # Higher weighted_score ranks first (cheaper supplier wins on cost).
    assert Decimal(ranked[0]["weighted_score"]) >= Decimal(ranked[1]["weighted_score"])
    assert r["final_summary"]["suppliers_ranked"] == 2
    assert r["final_summary"]["top_ranked_supplier_name"] == ranked[0]["supplier_name"]


# ---- Mandatory eligibility kept separate from scoring ---------------------


def test_mandatory_failure_excluded_from_ranking(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1,
        compliance_result="non_compliant", mandatory=True,
    )
    r = _report(v2_buyer_client, str(s["project"].id))
    row = r["ranking"][0]
    assert row["rank"] is None
    assert row["eligibility_status"] == "ineligible"
    assert row["not_ranked_reason"] == "supplier_ineligible"
    assert row["scoreable"] is False
    assert r["final_summary"]["suppliers_ranked"] == 0
    assert r["unresolved"]["non_compliant_checks"] >= 1


# ---- Unknown is never a pass ----------------------------------------------


def test_unknown_not_treated_as_pass(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1,
        compliance_result="unknown", mandatory=True,
    )
    r = _report(v2_buyer_client, str(s["project"].id))
    assert r["unresolved"]["unknown_checks"] >= 1
    row = r["ranking"][0]
    assert row["eligibility_status"] == "pending"
    assert row["rank"] is None
    assert row["not_ranked_reason"] == "supplier_pending"
    # A pending supplier is never counted as eligible/scoreable.
    assert r["final_summary"]["suppliers_eligible"] == 0


# ---- Currency / pricing basis restriction (from BidLevel/DecisionTrace) ---


def test_mixed_currency_cost_basis_uncomputable(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2,
        currencies=["USD", "EUR"],
    )
    r = _report(v2_buyer_client, str(s["project"].id))
    assert r["scores"]["cost_basis"] == "uncomputable"
    assert r["final_summary"]["cost_basis"] == "uncomputable"
    # Eligible suppliers with no computable cost never get a silent zero score.
    assert r["unresolved"]["suppliers_with_uncomputable_score"] >= 1
    assert all(row["weighted_score"] is None for row in r["ranking"])


# ---- Human review vs automated findings -----------------------------------


def test_human_review_distinct_from_automated(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    pid = str(s["project"].id)
    sid = str(s["suppliers"][0].id)

    before = _report(v2_buyer_client, pid)
    assert before["reviews"]["reviews"] == []
    assert before["final_summary"]["human_approvals_recorded"] == 0
    assert before["unresolved"]["suppliers_without_human_review"] == 1

    resp = v2_buyer_client.post(
        f"/projects/{pid}/suppliers/{sid}/review", json=_review_body("approved"))
    assert resp.status_code == 201, resp.text

    after = _report(v2_buyer_client, pid)
    assert len(after["reviews"]["reviews"]) == 1
    assert after["final_summary"]["human_approvals_recorded"] == 1
    assert after["unresolved"]["suppliers_without_human_review"] == 0
    # The automated ranking still stands on its own, separate from the review.
    assert after["ranking"][0]["rank"] == 1


# ---- Evidence / traceability ----------------------------------------------


def test_report_carries_evidence_linkage(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    r = _report(v2_buyer_client, str(s["project"].id))
    check = r["compliance"]["checks"][0]
    # Each finding traces back to the originating BOQ line and quote item.
    assert check["boq_item_id"] == str(s["boq"].id)
    assert check["quote_item_id"] == str(s["quotes"][0].id)
    assert "required_source_ref" in check and "quoted_source_ref" in check


# ---- Deterministic output --------------------------------------------------


def test_same_data_same_version(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2)
    pid = str(s["project"].id)
    a = _report(v2_buyer_client, pid)
    b = _report(v2_buyer_client, pid)
    assert a["meta"]["source_version"] == b["meta"]["source_version"]
    a["meta"].pop("generated_at"); b["meta"].pop("generated_at")
    assert a == b


# ---- Tenant isolation + role/auth gating ----------------------------------


def test_cross_tenant_report_is_404(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    other = _session_client(db_session, kind=OrganizationKind.BUYER.value,
                            role=MembershipRole.PROCUREMENT_OFFICER)
    resp = other.get(f"/projects/{s['project'].id}/report")
    assert resp.status_code == 404


def test_supplier_role_forbidden(v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    supplier = _session_client(db_session, kind=OrganizationKind.SUPPLIER.value,
                               role=MembershipRole.SUPPLIER_OWNER_ADMIN)
    resp = supplier.get(f"/projects/{s['project'].id}/report")
    assert resp.status_code == 403


def test_anonymous_report_is_401(anonymous_client, v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    resp = anonymous_client.get(f"/projects/{s['project'].id}/report")
    assert resp.status_code == 401
