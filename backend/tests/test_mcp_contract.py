"""MCP contract + REST↔MCP parity + unknown-state preservation tests.

Covers Slice 5 acceptance criteria:
 * Three read-only tools are registered with the expected names.
 * Each tool's envelope matches ``app.schemas.envelope.Envelope`` v1.0.
 * The payload of each MCP tool equals the corresponding REST endpoint body
   on the same seeded project (no duplicated calculations in the MCP layer).
 * SpecCheck ``unknown`` / eligibility ``pending`` / DecisionTrace
   incomputable rows are preserved and surfaced in ``envelope.unknowns`` —
   never silently converted.
 * ``model_info`` for deterministic tools carries the exact Slice 5 shape
   (``provider=None``, ``model=None``, ``local=True``,
   ``approx_cost_usd="0.00"``, ``latency_ms`` integer).

DB fixtures reuse the SAVEPOINT-nested ``db_session`` from conftest. The
MCP ``@server.tool`` wrappers go through ``SessionLocal`` and so do not see
the test session; the data-driven assertions therefore call the
``*_impl`` functions with the test session directly, and the pure
MCP-wiring assertions use a non-existent project id so no DB rows are
needed.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.mcp.server import (
    SPECIALIST_VERSION,
    compliance_checks_impl,
    riskgraph_impl,
    scores_impl,
    server,
)
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


# ---- Scenario builder --------------------------------------------------------


def _build_scenario(
    db: Session,
    *,
    num_suppliers: int = 2,
    compliance_result: str = "compliant",
    mandatory: bool = True,
    boq_voltage: str = "415V",
    quote_voltage: str = "415V",
    unit_prices: list[Decimal] | None = None,
    include_compliance_rows: bool = True,
) -> dict[str, Any]:
    project = Project(name="Slice 5 MCP", status="draft")
    db.add(project)
    db.flush()

    boq_doc = Document(
        project_id=project.id, type="boq", filename="boq.pdf",
        storage_ref="/dev/null", parse_status="parsed",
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

    unit_prices = unit_prices or [Decimal("100")] * num_suppliers

    suppliers: list[Supplier] = []
    quotes: list[QuoteItem] = []
    matches: list[ItemMatch] = []
    checks: list[ComplianceCheck] = []
    for i in range(num_suppliers):
        s = Supplier(name=f"S5 Supplier {i}")
        db.add(s)
        db.flush()
        suppliers.append(s)

        q_doc = Document(
            project_id=project.id, type="quotation",
            filename=f"q_{i}.pdf", storage_ref="/dev/null",
            parse_status="parsed",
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
            currency="USD",
            lead_time_weeks=4,
            warranty_months=12,
            discount_pct=Decimal("0"),
            tax_pct=Decimal("0"),
            freight=Decimal("0"),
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

        if include_compliance_rows:
            c = ComplianceCheck(
                project_id=project.id,
                boq_item_id=boq.id,
                quote_item_id=q.id,
                item_match_id=m.id,
                attribute="voltage",
                required_value=boq_voltage,
                quoted_value=quote_voltage,
                result=compliance_result,
                reason=(
                    "exact_match" if compliance_result == "compliant"
                    else ("missing_quote_value" if compliance_result == "unknown"
                          else "mismatch")
                ),
                mandatory=mandatory,
                provisional=False,
            )
            db.add(c)
            db.flush()
            checks.append(c)

    db.flush()
    return {
        "project": project, "boq": boq, "suppliers": suppliers,
        "quotes": quotes, "matches": matches, "checks": checks,
    }


# ---- 1. MCP wiring (tools/list + call_tool) ---------------------------------


def test_list_tools_returns_three_slice5_tools():
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert "riskgraph.get" in names
    assert "decisions.scores" in names
    assert "compliance.checks.list" in names


def test_each_registered_tool_has_description():
    tools = asyncio.run(server.list_tools())
    for t in tools:
        if t.name in {"riskgraph.get", "decisions.scores", "compliance.checks.list"}:
            assert t.description, f"Tool {t.name} must carry a description"


def test_call_tool_project_not_found_returns_failed_envelope():
    # Uses the real SessionLocal (no project with this UUID exists) — just
    # exercises the MCP wire path end-to-end through CallToolResult.
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "riskgraph.get", {"project_id": pid},
    ))
    structured = result.structured_content
    assert isinstance(structured, dict)
    assert result.is_error is False  # transport-level ok; application-level fail
    assert structured["status"] == "failed"
    assert structured["error"]["code"] == "project_not_found"
    assert structured["specialist"] == "riskgraph"
    assert structured["envelope_version"] == "1.0"
    assert structured["model_info"]["local"] is True
    assert structured["model_info"]["approx_cost_usd"] == "0.00"
    assert isinstance(structured["model_info"]["latency_ms"], int)


def test_riskgraph_impl_rejects_invalid_uuid():
    env = riskgraph_impl(None, "not-a-uuid")  # type: ignore[arg-type]
    assert env["status"] == "failed"
    assert env["error"]["code"] == "validation_error"


def test_scores_impl_rejects_invalid_uuid():
    env = scores_impl(None, "")  # type: ignore[arg-type]
    assert env["status"] == "failed"
    assert env["error"]["code"] == "validation_error"


def test_compliance_impl_rejects_invalid_uuid():
    env = compliance_checks_impl(None, "")  # type: ignore[arg-type]
    assert env["status"] == "failed"
    assert env["error"]["code"] == "validation_error"


# ---- 2. REST↔MCP parity on the same seeded project --------------------------


def test_riskgraph_mcp_payload_matches_rest_body(client, db_session):
    s = _build_scenario(db_session, num_suppliers=2)
    pid = s["project"].id

    rest = client.get(f"/projects/{pid}/riskgraph").json()
    env = riskgraph_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "riskgraph"
    assert env["payload"] == rest


def test_scores_mcp_payload_matches_rest_body(client, db_session):
    s = _build_scenario(db_session, num_suppliers=2)
    pid = s["project"].id

    rest = client.get(f"/projects/{pid}/decisions/scores").json()
    env = scores_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "decisions.scores"
    assert env["payload"] == rest


def test_compliance_mcp_payload_matches_rest_body(client, db_session):
    s = _build_scenario(db_session, num_suppliers=2)
    pid = s["project"].id

    rest = client.get(f"/projects/{pid}/compliance-checks").json()
    env = compliance_checks_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "compliance.checks"
    assert env["payload"] == rest


# ---- 3. Unknown-state preservation ------------------------------------------


def test_speccheck_unknown_is_preserved_and_surfaced_in_unknowns(db_session):
    s = _build_scenario(
        db_session,
        num_suppliers=1,
        compliance_result="unknown",
        boq_voltage="415V",
        quote_voltage="415V",
    )
    env = compliance_checks_impl(db_session, str(s["project"].id))

    assert env["status"] == "ok"
    # Payload.effective_result is still 'unknown', not flipped to compliant.
    results = {c["effective_result"] for c in env["payload"]["checks"]}
    assert "unknown" in results
    assert "compliant" not in results
    # Unknowns channel carries at least one entry for the unknown row.
    assert len(env["unknowns"]) >= 1
    assert all(
        isinstance(u["field_name"], str) and isinstance(u["reason"], str)
        for u in env["unknowns"]
    )
    # Non-compliant / unknown effective result forces escalation.
    assert env["human_escalation_required"] is True


def test_eligibility_pending_is_preserved_in_riskgraph_envelope(db_session):
    # Mandatory attribute on BOQ, no ComplianceCheck row persisted -> pending.
    s = _build_scenario(
        db_session,
        num_suppliers=1,
        mandatory=True,
        include_compliance_rows=False,
    )
    env = riskgraph_impl(db_session, str(s["project"].id))

    suppliers = env["payload"]["suppliers"]
    assert len(suppliers) == 1
    assert suppliers[0]["eligibility"]["status"] == "pending"
    # Pending reasons recorded in payload and escalation signalled.
    assert len(suppliers[0]["eligibility"]["pending_reasons"]) >= 1
    assert env["human_escalation_required"] is True
    # And at least one pending reason is replicated into envelope.unknowns.
    assert len(env["unknowns"]) >= 1


def test_decisiontrace_incomputable_supplier_weighted_score_is_none(db_session):
    # Make the supplier pending (same as above) -> scores say scoreable=False,
    # weighted_score=None, incomputable_reasons populated. Nothing is silently
    # zero.
    s = _build_scenario(
        db_session,
        num_suppliers=1,
        mandatory=True,
        include_compliance_rows=False,
    )
    env = scores_impl(db_session, str(s["project"].id))

    scored = env["payload"]["suppliers"]
    assert len(scored) == 1
    assert scored[0]["scoreable"] is False
    assert scored[0]["weighted_score"] is None  # not 0, not "0.00"
    assert "supplier_pending" in scored[0]["incomputable_reasons"]
    for comp in ("cost", "compliance", "delivery", "warranty", "risk"):
        assert scored[0][comp]["value"] is None
    assert env["human_escalation_required"] is True


# ---- 4. model_info contract for deterministic tools --------------------------


def test_envelope_model_info_populated_with_slice5_contract(client, db_session):
    s = _build_scenario(db_session, num_suppliers=1)
    env = riskgraph_impl(db_session, str(s["project"].id))

    mi = env["model_info"]
    assert mi["provider"] is None
    assert mi["model"] is None
    assert mi["local"] is True
    assert mi["approx_cost_usd"] == "0.00"
    assert isinstance(mi["latency_ms"], int)
    assert mi["latency_ms"] >= 0


def test_specialist_version_is_slice5_version_tag():
    # Grep-able: the spec version lives in app.mcp.server and must stay in
    # step across all tools.
    env = riskgraph_impl(None, "not-a-uuid")  # type: ignore[arg-type]
    assert env["specialist_version"] == SPECIALIST_VERSION
