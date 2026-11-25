"""Focused unit tests for ``_compute_eligibility`` — Issue K fix.

These tests do NOT touch the database: they construct transient ORM
instances and call the pure function directly. That keeps them runnable
before migration 20261122_0006 is applied.
"""

from __future__ import annotations

from uuid import uuid4

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch, MatchStatus
from app.services.risk import _compute_eligibility


def _boq(mandatory: list[str]) -> BoqItem:
    return BoqItem(
        id=uuid4(),
        line_no=1,
        attributes={"attributes": {}, "mandatory": mandatory},
    )


def _match(boq_id, status: str = MatchStatus.CONFIRMED.value) -> ItemMatch:
    return ItemMatch(
        id=uuid4(),
        boq_item_id=boq_id,
        quote_item_id=uuid4(),
        similarity_score=0.9,
        status=status,
    )


def _check(
    match_id, boq_id, attr: str, *,
    result: str = "compliant", override: str | None = None,
) -> ComplianceCheck:
    return ComplianceCheck(
        id=uuid4(),
        item_match_id=match_id,
        boq_item_id=boq_id,
        quote_item_id=uuid4(),
        attribute=attr,
        required_value="x",
        quoted_value="x",
        result=result,
        reason="ok",
        mandatory=True,
        provisional=False,
        override_result=override,
    )


# ---- 1. single confirmed match -----------------------------------------------


def test_single_confirmed_match_compliant_is_eligible():
    boq = _boq(["voltage"])
    m = _match(boq.id)
    c = _check(m.id, boq.id, "voltage", result="compliant")
    out = _compute_eligibility(
        supplier_id=uuid4(),
        boqs={boq.id: boq},
        confirmed_matches=[m],
        suggested_matches=[],
        checks_by_match_attr={(m.id, "voltage"): c},
    )
    assert out["status"] == "eligible"
    assert out["gate_reasons"] == []
    assert out["pending_reasons"] == []


def test_single_confirmed_match_non_compliant_is_ineligible():
    """Guards that the one-match path still fires the hard gate."""
    boq = _boq(["voltage"])
    m = _match(boq.id)
    c = _check(m.id, boq.id, "voltage", result="non_compliant")
    out = _compute_eligibility(
        supplier_id=uuid4(),
        boqs={boq.id: boq},
        confirmed_matches=[m],
        suggested_matches=[],
        checks_by_match_attr={(m.id, "voltage"): c},
    )
    assert out["status"] == "ineligible"
    assert len(out["gate_reasons"]) == 1


# ---- 2. multiple confirmed matches on the same BOQ line ----------------------


def test_multiple_confirmed_matches_for_boq_line_is_pending():
    boq = _boq(["voltage"])
    m1 = _match(boq.id)
    m2 = _match(boq.id)
    c1 = _check(m1.id, boq.id, "voltage", result="compliant")
    c2 = _check(m2.id, boq.id, "voltage", result="compliant")
    out = _compute_eligibility(
        supplier_id=uuid4(),
        boqs={boq.id: boq},
        confirmed_matches=[m1, m2],
        suggested_matches=[],
        checks_by_match_attr={
            (m1.id, "voltage"): c1,
            (m2.id, "voltage"): c2,
        },
    )
    assert out["status"] == "pending"
    reasons = [r["reason"] for r in out["pending_reasons"]]
    assert "multiple_confirmed_matches_for_boq_line" in reasons
    entry = next(
        r for r in out["pending_reasons"]
        if r["reason"] == "multiple_confirmed_matches_for_boq_line"
    )
    assert sorted(entry["item_match_ids"]) == sorted([str(m1.id), str(m2.id)])
    assert entry["line_no"] == boq.line_no
    # gate is never fired on this path — even though one check is "non_compliant"
    # would normally gate, ambiguity defers to the human.
    assert out["gate_reasons"] == []


def test_multiple_confirmed_matches_does_not_silently_pick_one():
    """If two confirmed matches disagree, the gate stays pending — the
    non_compliant row must not be ignored OR used to approve; the ambiguity
    is the point."""
    boq = _boq(["voltage"])
    m1 = _match(boq.id)
    m2 = _match(boq.id)
    c1 = _check(m1.id, boq.id, "voltage", result="compliant")
    c2 = _check(m2.id, boq.id, "voltage", result="non_compliant")
    out = _compute_eligibility(
        supplier_id=uuid4(),
        boqs={boq.id: boq},
        confirmed_matches=[m1, m2],
        suggested_matches=[],
        checks_by_match_attr={
            (m1.id, "voltage"): c1,
            (m2.id, "voltage"): c2,
        },
    )
    assert out["status"] == "pending"
    reasons = [r["reason"] for r in out["pending_reasons"]]
    assert reasons == ["multiple_confirmed_matches_for_boq_line"]
    assert out["gate_reasons"] == []


# ---- 3. review-approval gate consequence -------------------------------------


def test_multiple_confirmed_matches_blocks_approval_gate():
    """Mirrors the gate in app/api/reviews.py submit_review(): an approval
    is permitted only when status == 'eligible'. 'pending' (including the
    multi-match case) must never produce an approval."""
    boq = _boq(["voltage"])
    m1, m2 = _match(boq.id), _match(boq.id)
    c1 = _check(m1.id, boq.id, "voltage", result="compliant")
    c2 = _check(m2.id, boq.id, "voltage", result="compliant")
    out = _compute_eligibility(
        supplier_id=uuid4(),
        boqs={boq.id: boq},
        confirmed_matches=[m1, m2],
        suggested_matches=[],
        checks_by_match_attr={
            (m1.id, "voltage"): c1,
            (m2.id, "voltage"): c2,
        },
    )
    # Gate copied verbatim from submit_review:
    #   if payload.decision == "approved" and status_now != "eligible": raise 409
    status_now = out["status"]
    would_approve = (status_now == "eligible")
    assert status_now == "pending"
    assert not would_approve, (
        "multi-match ambiguity must block the approval path; "
        "a human must resolve which match is authoritative first"
    )
