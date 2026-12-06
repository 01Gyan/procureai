"""Task 8 integration tests — hit the actual FastAPI routes.

Data is inserted directly via the ORM against the test's SAVEPOINT-nested
session (see ``conftest.py``); every test rolls back automatically. These
tests complement the DB-free unit tests by exercising the HTTP path, the
response Pydantic serialisation, the DB side effects and the SpecCheck
service — the layers the earlier unit tests could not reach.

Not covered here: concurrency against the advisory lock — the existing
``TestClient``/SAVEPOINT fixture is single-connection and would not
reliably model two concurrent writers. Left as unverified.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.review import Review
from app.models.supplier import Supplier
from app.services.speccheck import run_speccheck


# --- Shared builder -----------------------------------------------------------


def _build_scenario(
    db,
    *,
    num_suppliers: int = 2,
    compliance_result: str = "compliant",
    mandatory: bool = True,
    currencies: list[str] | None = None,
    unit_prices: list[Decimal] | None = None,
    lead_weeks: list[int | None] | None = None,
    warranty_months: list[int | None] | None = None,
    with_landed: bool = True,
    boq_voltage: str = "415V",
    quote_voltage: str = "415V",
    org_id=None,
    supplier_org_id=None,
) -> dict[str, Any]:
    # Suppliers default to the project's tenant so the V2 cross-tenant
    # guard on review/match/document endpoints doesn't block in-tenant
    # writes. Callers can pass supplier_org_id explicitly to test leaks.
    if supplier_org_id is None:
        supplier_org_id = org_id
    """One BOQ line + N suppliers, each with 1 confirmed match + 1 check.

    All suppliers eligible by default. Pass ``compliance_result='non_compliant'``
    (mandatory) to force ineligible, ``'unknown'`` to force pending. The
    ``*_voltage`` pair controls what a SpecCheck re-run would recompute.
    """
    project = Project(name="T8 integration", status="draft", organization_id=org_id)
    db.add(project)
    db.flush()

    # Migration 0010 makes organization_id / uploader_organization_id
    # NOT NULL on document. Tests predate that migration so we stamp
    # both from the project's org when one is given; None preserves
    # the legacy behavior for org_id=None callers (if any still pass).
    boq_doc = Document(
        project_id=project.id, type="boq", filename="boq.pdf",
        storage_ref="/dev/null", parse_status="parsed",
        organization_id=org_id, uploader_organization_id=org_id,
    )
    db.add(boq_doc)
    db.flush()

    boq = BoqItem(
        project_id=project.id,
        source_document_id=boq_doc.id,
        line_no=1,
        description="MCCB 100A 4P",
        item_code="BOQ-001",
        quantity=Decimal("10"),
        unit="pcs",
        attributes={
            "attributes": {"voltage": boq_voltage},
            "mandatory": ["voltage"] if mandatory else [],
        },
    )
    db.add(boq)
    db.flush()

    currencies = currencies or ["USD"] * num_suppliers
    unit_prices = unit_prices or [Decimal("100")] * num_suppliers
    lead_weeks = lead_weeks if lead_weeks is not None else [4] * num_suppliers
    warranty_months = (
        warranty_months if warranty_months is not None else [12] * num_suppliers
    )

    suppliers: list[Supplier] = []
    quotes: list[QuoteItem] = []
    matches: list[ItemMatch] = []
    checks: list[ComplianceCheck] = []
    for i in range(num_suppliers):
        s = Supplier(name=f"T8 Supplier {i}", organization_id=supplier_org_id)
        db.add(s)
        db.flush()
        suppliers.append(s)

        q_doc = Document(
            project_id=project.id, type="quotation",
            filename=f"q_{i}.pdf", storage_ref="/dev/null",
            parse_status="parsed",
            organization_id=org_id,
            uploader_organization_id=supplier_org_id,
        )
        db.add(q_doc)
        db.flush()

        q = QuoteItem(
            project_id=project.id,
            source_document_id=q_doc.id,
            supplier_id=s.id,
            line_no=1,
            description="MCCB 100A",
            quantity=Decimal("10"),
            unit="pcs",
            unit_price=unit_prices[i],
            currency=currencies[i],
            lead_time_weeks=lead_weeks[i],
            warranty_months=warranty_months[i],
            discount_pct=Decimal("0") if with_landed else None,
            tax_pct=Decimal("0") if with_landed else None,
            freight=Decimal("0") if with_landed else None,
            line_total=unit_prices[i] * Decimal("10"),
            attributes={"attributes": {"voltage": quote_voltage}, "mandatory": []},
        )
        db.add(q)
        db.flush()
        quotes.append(q)

        m = ItemMatch(
            project_id=project.id,
            boq_item_id=boq.id,
            quote_item_id=q.id,
            similarity_score=Decimal("0.95"),
            status="confirmed",
        )
        db.add(m)
        db.flush()
        matches.append(m)

        c = ComplianceCheck(
            project_id=project.id,
            boq_item_id=boq.id,
            quote_item_id=q.id,
            item_match_id=m.id,
            attribute="voltage",
            required_value=boq_voltage,
            quoted_value=quote_voltage,
            result=compliance_result,
            reason="exact_match" if compliance_result == "compliant" else "mismatch",
            mandatory=mandatory,
            provisional=False,
        )
        db.add(c)
        db.flush()
        checks.append(c)

    db.flush()
    return {
        "project": project, "boq": boq, "boq_doc": boq_doc,
        "suppliers": suppliers, "quotes": quotes, "matches": matches, "checks": checks,
    }


def _review_body(decision: str, *, reviewer: str = "Gyan", rationale: str = "tested") -> dict:
    return {"decision": decision, "reviewer": reviewer, "rationale": rationale}


def _as_decimal(v: Any) -> Decimal:
    return Decimal(str(v))


# ============================================================================
# G1 — review-approval gate end-to-end
# ============================================================================


def test_approve_eligible_supplier_returns_201(client, v2_buyer_client, db_session):
    s = _build_scenario(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1)
    project_id = str(s["project"].id)
    supplier_id = str(s["suppliers"][0].id)

    resp = v2_buyer_client.post(
        f"/projects/{project_id}/suppliers/{supplier_id}/review",
        json=_review_body("approved"),
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["supersedes_previous_decision"] is False
    assert body["review"]["decision"] == "approved"
    # Phase 1 auth: a validated session stamps identity_verified=True.
    # This asserts "the request carried a valid session", not "the individual
    # reviewer is uniquely identified" — see REVIEW_IDENTITY_WARNING.
    assert body["review"]["identity_verified"] is True
    assert body["review"]["eligibility_snapshot"]["status"] == "eligible"
    assert body["review"]["superseded_snapshots"] == []
    assert "identity_warning" in body
    # DB side effect — row persisted.
    row = db_session.scalar(
        select(Review).where(Review.project_id == s["project"].id)
    )
    assert row is not None
    assert row.decision == "approved"
    assert row.identity_verified is True


def test_approve_ineligible_supplier_returns_409(client, v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1, compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="240V",  # make the mismatch real
    )
    project_id = str(s["project"].id)
    supplier_id = str(s["suppliers"][0].id)

    resp = v2_buyer_client.post(
        f"/projects/{project_id}/suppliers/{supplier_id}/review",
        json=_review_body("approved"),
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "ineligible_supplier"
    assert detail["supplier_eligibility"]["status"] == "ineligible"
    assert len(detail["supplier_eligibility"]["gate_reasons"]) >= 1
    # No Review row persisted.
    assert db_session.scalar(select(Review).where(Review.project_id == s["project"].id)) is None


def test_approve_pending_supplier_returns_409(client, v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1, compliance_result="unknown",
    )
    project_id = str(s["project"].id)
    supplier_id = str(s["suppliers"][0].id)

    resp = v2_buyer_client.post(
        f"/projects/{project_id}/suppliers/{supplier_id}/review",
        json=_review_body("approved"),
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "pending_eligibility"
    assert detail["supplier_eligibility"]["status"] == "pending"
    assert len(detail["supplier_eligibility"]["pending_reasons"]) >= 1
    assert db_session.scalar(select(Review).where(Review.project_id == s["project"].id)) is None


def test_reject_ineligible_supplier_succeeds(client, v2_buyer_client, db_session):
    """Rejection and needs_more_info must work in any eligibility state."""
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1, compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="240V",
    )
    project_id = str(s["project"].id)
    supplier_id = str(s["suppliers"][0].id)

    resp = v2_buyer_client.post(
        f"/projects/{project_id}/suppliers/{supplier_id}/review",
        json=_review_body("rejected", rationale="voltage mismatch"),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["review"]["decision"] == "rejected"


# ============================================================================
# G5 — supersession snapshot
# ============================================================================


def test_second_review_supersedes_with_200_and_snapshot(client, v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=1, org_id=v2_buyer_client.buyer_org_id)
    project_id = str(s["project"].id)
    supplier_id = str(s["suppliers"][0].id)
    url = f"/projects/{project_id}/suppliers/{supplier_id}/review"

    first = v2_buyer_client.post(url, json=_review_body("approved", rationale="first pass"))
    assert first.status_code == 201, first.text
    second = v2_buyer_client.post(url, json=_review_body("needs_more_info", rationale="pause"))
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["supersedes_previous_decision"] is True
    assert body["review"]["decision"] == "needs_more_info"
    assert len(body["review"]["superseded_snapshots"]) == 1
    prior = body["review"]["superseded_snapshots"][0]
    assert prior["decision"] == "approved"
    assert prior["rationale"] == "first pass"
    assert "superseded_at" in prior
    assert prior["eligibility_snapshot"]["status"] == "eligible"
    # DB row has just one review (UNIQUE), with the prior state preserved.
    rows = list(db_session.scalars(
        select(Review).where(Review.project_id == s["project"].id)
    ).all())
    assert len(rows) == 1
    assert rows[0].decision == "needs_more_info"
    assert len(rows[0].superseded_snapshots) == 1


# ============================================================================
# G2 — compliance override notes preservation + clearing
# ============================================================================


def test_override_notes_preserved_when_omitted(client, v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=1, org_id=v2_buyer_client.buyer_org_id)
    check_id = str(s["checks"][0].id)
    url = f"/compliance-checks/{check_id}/override"

    r1 = v2_buyer_client.post(url, json={
        "override_result": "compliant", "reviewer": "Gyan",
        "notes": "first pass",
    })
    assert r1.status_code == 200, r1.text
    assert r1.json()["notes"] == "first pass"

    # Second POST omits "notes" entirely — must preserve.
    r2 = v2_buyer_client.post(url, json={
        "override_result": "unknown", "reviewer": "Gyan",
    })
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["notes"] == "first pass", "notes must be preserved when absent"
    assert body["override_result"] == "unknown"
    assert body["effective_result"] == "unknown"
    assert body["identity_verified"] is True
    # Automated columns untouched.
    db_session.expire_all()
    row = db_session.get(ComplianceCheck, s["checks"][0].id)
    assert row.result == "compliant"
    assert row.notes == "first pass"
    assert row.override_result == "unknown"


def test_override_notes_cleared_on_explicit_null(client, v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=1, org_id=v2_buyer_client.buyer_org_id)
    check_id = str(s["checks"][0].id)
    url = f"/compliance-checks/{check_id}/override"

    r1 = v2_buyer_client.post(url, json={
        "override_result": "compliant", "reviewer": "Gyan",
        "notes": "about to clear",
    })
    assert r1.status_code == 200
    r2 = v2_buyer_client.post(url, json={
        "override_result": "compliant", "reviewer": "Gyan",
        "notes": None,
    })
    assert r2.status_code == 200, r2.text
    assert r2.json()["notes"] is None
    db_session.expire_all()
    row = db_session.get(ComplianceCheck, s["checks"][0].id)
    assert row.notes is None


# ============================================================================
# G7 — SpecCheck preservation of override (and refresh-on-clear)
# ============================================================================


def test_speccheck_rerun_preserves_active_override(client, v2_buyer_client, db_session):
    """Active override: row stays frozen on re-run — original result and
    override are both preserved."""
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1, compliance_result="non_compliant",
        # BOQ and quote attrs match — so a re-run WOULD compute "compliant"
        # if preservation were not in force.
        boq_voltage="415V", quote_voltage="415V",
    )
    check_id = str(s["checks"][0].id)

    r = v2_buyer_client.post(
        f"/compliance-checks/{check_id}/override",
        json={"override_result": "compliant", "reviewer": "Gyan",
              "override_reason": "revision B datasheet"},
    )
    assert r.status_code == 200, r.text

    outcome = run_speccheck(db_session, s["project"].id)
    db_session.commit()
    assert outcome.rows_preserved_reviewed == 1
    assert outcome.rows_updated == 0

    db_session.expire_all()
    row = db_session.get(ComplianceCheck, s["checks"][0].id)
    assert row.result == "non_compliant"
    assert row.override_result == "compliant"
    assert row.effective_result == "compliant"
    assert row.override_reason == "revision B datasheet"


def test_speccheck_rerun_after_cleared_override_refreshes_automated_columns(
    client, v2_buyer_client, db_session,
):
    """Cleared override (override_result=null) must re-enter the else branch
    so stale automated columns refresh on the next re-run."""
    s = _build_scenario(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1, compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="415V",  # re-run will compute compliant
    )
    check_id = str(s["checks"][0].id)

    # Set and then clear the override in two POSTs.
    r1 = v2_buyer_client.post(
        f"/compliance-checks/{check_id}/override",
        json={"override_result": "compliant", "reviewer": "Gyan"},
    )
    assert r1.status_code == 200
    r2 = v2_buyer_client.post(
        f"/compliance-checks/{check_id}/override",
        json={"override_result": None, "reviewer": "Gyan"},
    )
    assert r2.status_code == 200
    assert r2.json()["override_result"] is None

    outcome = run_speccheck(db_session, s["project"].id)
    db_session.commit()
    assert outcome.rows_updated == 1
    assert outcome.rows_preserved_reviewed == 0

    db_session.expire_all()
    row = db_session.get(ComplianceCheck, s["checks"][0].id)
    assert row.override_result is None
    assert row.result == "compliant", "automated columns must refresh after clear"
    assert row.effective_result == "compliant"


# ============================================================================
# G6 — RiskGraph endpoint shape + evidence refs + disclaimer
# ============================================================================


def test_riskgraph_returns_shape_and_disclaimer(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    project_id = str(s["project"].id)

    r = v2_buyer_client.get(f"/projects/{project_id}/riskgraph")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "RiskGraph" in body["disclaimer"]
    assert len(body["suppliers"]) == 2
    for entry in body["suppliers"]:
        assert entry["supplier_id"]
        assert entry["supplier_name"].startswith("T8 Supplier")
        assert entry["eligibility"]["status"] == "eligible"
        assert entry["eligibility"]["gate_reasons"] == []
        for key in (
            "mandatory_non_compliance", "non_mandatory_non_compliance",
            "unknown_attributes", "open_anomalies", "data_gaps",
            "single_source_items",
        ):
            assert key in entry["risks"]


def test_riskgraph_ineligible_carries_evidence_refs(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, num_suppliers=1, compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="240V",
        org_id=v2_buyer_client.buyer_org_id,
    )
    project_id = str(s["project"].id)
    r = v2_buyer_client.get(f"/projects/{project_id}/riskgraph")
    assert r.status_code == 200
    body = r.json()
    one = body["suppliers"][0]
    assert one["eligibility"]["status"] == "ineligible"
    gate = one["eligibility"]["gate_reasons"]
    assert len(gate) == 1
    g = gate[0]
    assert g["compliance_check_id"]
    assert g["boq_item_id"]
    assert g["quote_item_id"]
    assert g["attribute"] == "voltage"
    assert g["automated_result"] == "non_compliant"
    assert g["effective_result"] == "non_compliant"


# ============================================================================
# G3 — DecisionTrace weights + uncomputable paths
# ============================================================================


def test_decisiontrace_weights_are_the_documented_split(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    project_id = str(s["project"].id)
    r = v2_buyer_client.get(f"/projects/{project_id}/decisions/scores")
    assert r.status_code == 200, r.text
    body = r.json()
    w = body["weights"]
    assert _as_decimal(w["cost"]) == Decimal("0.35")
    assert _as_decimal(w["compliance"]) == Decimal("0.30")
    assert _as_decimal(w["delivery"]) == Decimal("0.15")
    assert _as_decimal(w["warranty"]) == Decimal("0.10")
    assert _as_decimal(w["risk"]) == Decimal("0.10")
    # Sum = 1.00 — invariant of the weighted scheme.
    total = sum(_as_decimal(w[k]) for k in ("cost", "compliance", "delivery", "warranty", "risk"))
    assert total == Decimal("1.00")
    # With identical inputs across suppliers the weighted score should be 100.
    for sup in body["suppliers"]:
        assert sup["scoreable"] is True
        assert _as_decimal(sup["weighted_score"]) == Decimal("100.00")


def test_decisiontrace_cross_supplier_currency_mismatch_is_uncomputable(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, num_suppliers=2, currencies=["USD", "EUR"],
        org_id=v2_buyer_client.buyer_org_id,
    )
    project_id = str(s["project"].id)
    r = v2_buyer_client.get(f"/projects/{project_id}/decisions/scores")
    assert r.status_code == 200
    body = r.json()
    assert body["cost_basis"] == "uncomputable"
    assert "currency" in body["cost_basis_detail"]["reason"]
    assert sorted(body["cost_basis_detail"]["currencies"]) == ["EUR", "USD"]
    for sup in body["suppliers"]:
        assert sup["cost"]["value"] is None
        assert sup["weighted_score"] is None


def test_decisiontrace_missing_lead_time_makes_weighted_none(v2_buyer_client, db_session):
    s = _build_scenario(
        db_session, num_suppliers=2, lead_weeks=[4, None],
        org_id=v2_buyer_client.buyer_org_id,
    )
    project_id = str(s["project"].id)
    r = v2_buyer_client.get(f"/projects/{project_id}/decisions/scores")
    assert r.status_code == 200
    body = r.json()
    bad = [sup for sup in body["suppliers"] if sup["delivery"]["value"] is None]
    good = [sup for sup in body["suppliers"] if sup["delivery"]["value"] is not None]
    assert len(bad) == 1 and len(good) == 1
    assert bad[0]["weighted_score"] is None
    assert "missing:delivery" in bad[0]["incomputable_reasons"]
    # The healthy supplier is still scoreable.
    assert good[0]["weighted_score"] is not None
