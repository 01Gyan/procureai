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
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.mcp.server import (
    SPECIALIST_VERSION,
    anomaly_flags_list_impl,
    bidlevel_impl,
    build_server,
    compliance_checks_impl,
    riskgraph_impl,
    scores_impl,
    server,
)
from app.models.anomaly_flag import AnomalyFlag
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
    org_id=None,
    supplier_org_id=None,
) -> dict[str, Any]:
    if supplier_org_id is None:
        supplier_org_id = org_id
    project = Project(name="Slice 5 MCP", status="draft", organization_id=org_id)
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
        s = Supplier(name=f"S5 Supplier {i}", organization_id=supplier_org_id)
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
    assert "bidlevel.get" in names
    assert "anomaly.flags.list" in names
    # Write tools MUST NOT be registered — see server.py:13–16 policy.
    assert "anomaly.scan.run" not in names
    assert "speccheck.evaluate" not in names


def test_each_registered_tool_has_description():
    tools = asyncio.run(server.list_tools())
    for t in tools:
        if t.name in {
            "riskgraph.get", "decisions.scores",
            "compliance.checks.list", "bidlevel.get",
            "anomaly.flags.list",
        }:
            assert t.description, f"Tool {t.name} must carry a description"


_SLICE5_TOOL_NAMES = {
    "riskgraph.get",
    "decisions.scores",
    "compliance.checks.list",
    "bidlevel.get",
    "anomaly.flags.list",
    # T20–T29 specialists (tenant-gated per call, see test_mcp_tenant_binding.py)
    "leadtime.predict",
    "schedule.risk.assess",
    "speccheck.semantic.evaluate",
    "matching.rerank",
    "alternatives.find",
    "supplier.prequalify",
}


def test_build_server_registers_all_tools_on_each_independent_instance():
    # Dual-transport contract: two separately constructed MCPServer instances
    # must each carry the full 11-tool set with identical names + descriptions.
    # If @server.tool decorators ever come back, one of these builds will be
    # missing tools and this test will fail.
    srv_a = build_server()
    srv_b = build_server()
    assert srv_a is not srv_b

    tools_a = {t.name: t.description for t in asyncio.run(srv_a.list_tools())}
    tools_b = {t.name: t.description for t in asyncio.run(srv_b.list_tools())}

    assert set(tools_a) == _SLICE5_TOOL_NAMES
    assert set(tools_b) == _SLICE5_TOOL_NAMES
    assert tools_a == tools_b  # same names + same descriptions on both


def test_call_tool_without_token_unauthorized_returns_failed_envelope():
    # Exercises the MCP wire path end-to-end through CallToolResult.
    # Project-not-found under a valid token: test_mcp_tenant_binding.py.
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "riskgraph.get", {"project_id": pid},
    ))
    structured = result.structured_content
    assert isinstance(structured, dict)
    assert result.is_error is False  # transport-level ok; application-level fail
    assert structured["status"] == "failed"
    # No MCP token → the tenant gate denies before any project lookup.
    assert structured["error"]["code"] == "unauthorized"
    assert structured["specialist"] == "riskgraph"
    assert structured["envelope_version"] == "1.0"
    assert structured["model_info"]["local"] is True
    assert structured["model_info"]["approx_cost_usd"] == "0.00"
    assert isinstance(structured["model_info"]["latency_ms"], int)


def test_call_tool_scores_without_token_unauthorized_returns_failed_envelope():
    # Parity with the riskgraph call_tool test above — exercises the MCP wire
    # path end-to-end for decisions.scores.
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "decisions.scores", {"project_id": pid},
    ))
    structured = result.structured_content
    assert result.is_error is False
    assert structured["status"] == "failed"
    # No MCP token → the tenant gate denies before any project lookup.
    assert structured["error"]["code"] == "unauthorized"
    assert structured["specialist"] == "decisions.scores"
    assert structured["envelope_version"] == "1.0"


def test_call_tool_compliance_without_token_unauthorized_returns_failed_envelope():
    # Parity with the riskgraph call_tool test above — exercises the MCP wire
    # path end-to-end for compliance.checks.list.
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "compliance.checks.list", {"project_id": pid},
    ))
    structured = result.structured_content
    assert result.is_error is False
    assert structured["status"] == "failed"
    # No MCP token → the tenant gate denies before any project lookup.
    assert structured["error"]["code"] == "unauthorized"
    assert structured["specialist"] == "compliance.checks"
    assert structured["envelope_version"] == "1.0"


@pytest.mark.parametrize("tool_name", [
    "riskgraph.get",
    "decisions.scores",
    "compliance.checks.list",
    "bidlevel.get",
    "anomaly.flags.list",
])
def test_call_tool_missing_project_id_never_silently_succeeds(tool_name):
    """Calling any MCP tool with no project_id must not return a successful
    envelope. Either the SDK rejects via inputSchema (protocol-level error /
    exception), or the impl surfaces a failed envelope. Silent success is
    forbidden — pins the input-validation contract for all five tools."""
    try:
        result = asyncio.run(server.call_tool(tool_name, {}))
    except Exception:
        return  # SDK-level rejection is an acceptable outcome.
    # If the SDK let the call through, the structured content must be a
    # failed envelope — never status=ok with empty payload.
    structured = result.structured_content
    assert isinstance(structured, dict)
    assert structured.get("status") == "failed", (
        f"{tool_name} returned non-failed envelope on missing project_id"
    )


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


def test_riskgraph_mcp_payload_matches_rest_body(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    pid = s["project"].id

    rest = v2_buyer_client.get(f"/projects/{pid}/riskgraph").json()
    env = riskgraph_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "riskgraph"
    assert env["payload"] == rest


def test_scores_mcp_payload_matches_rest_body(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    pid = s["project"].id

    rest = v2_buyer_client.get(f"/projects/{pid}/decisions/scores").json()
    env = scores_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "decisions.scores"
    assert env["payload"] == rest


def test_compliance_mcp_payload_matches_rest_body(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    pid = s["project"].id

    rest = v2_buyer_client.get(f"/projects/{pid}/compliance-checks").json()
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


# ---- 5. BidLevel MCP tool contract ------------------------------------------


def test_bidlevel_impl_rejects_invalid_uuid():
    env = bidlevel_impl(None, "not-a-uuid")  # type: ignore[arg-type]
    assert env["status"] == "failed"
    assert env["error"]["code"] == "validation_error"
    assert env["specialist"] == "bidlevel"
    assert env["envelope_version"] == "1.0"


def test_call_tool_bidlevel_without_token_unauthorized_returns_failed_envelope():
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "bidlevel.get", {"project_id": pid},
    ))
    structured = result.structured_content
    assert isinstance(structured, dict)
    assert result.is_error is False  # transport ok; application-level failed
    assert structured["status"] == "failed"
    # No MCP token → the tenant gate denies before any project lookup.
    assert structured["error"]["code"] == "unauthorized"
    assert structured["specialist"] == "bidlevel"
    assert structured["model_info"]["local"] is True
    assert structured["model_info"]["approx_cost_usd"] == "0.00"
    assert isinstance(structured["model_info"]["latency_ms"], int)


def test_bidlevel_mcp_payload_matches_rest_body(v2_buyer_client, db_session):
    s = _build_scenario(db_session, num_suppliers=2, org_id=v2_buyer_client.buyer_org_id)
    pid = s["project"].id

    rest = v2_buyer_client.get(f"/projects/{pid}/bidlevel").json()
    env = bidlevel_impl(db_session, str(pid))

    assert env["status"] == "ok"
    assert env["specialist"] == "bidlevel"
    assert env["payload"] == rest
    # Confidence is NOT invented — rule 7.
    assert env["confidence"] is None
    # Identifiers preserved: BOQ line + supplier ids in payload.
    payload = env["payload"]
    assert str(s["boq"].id) in {line["boq_item_id"] for line in payload["lines"]}
    supplier_ids_in_payload = {
        sup["supplier_id"] for sup in payload["suppliers"]
    }
    for sup in s["suppliers"]:
        assert str(sup.id) in supplier_ids_in_payload


def test_bidlevel_envelope_shape_and_commercial_fields(db_session):
    # Scenario with missing freight → cost_basis demotes to 'quoted' and
    # missing_landed_fields carries 'freight'; BidLevel wrapper must expose
    # that as an unknowns entry per cell.
    s = _build_scenario(db_session, num_suppliers=2)
    # Blank freight/discount so the missing-landed path fires.
    for q in s["quotes"]:
        q.freight = None
        q.discount_pct = None
    db_session.flush()

    env = bidlevel_impl(db_session, str(s["project"].id))
    assert env["status"] == "ok"
    assert env["envelope_version"] == "1.0"
    assert env["specialist"] == "bidlevel"
    assert env["specialist_version"] == SPECIALIST_VERSION
    # model_info Slice-5 shape.
    mi = env["model_info"]
    assert mi["local"] is True
    assert mi["approx_cost_usd"] == "0.00"
    assert isinstance(mi["latency_ms"], int)
    # Payload cells carry the per-cell commercial limitation fields.
    payload = env["payload"]
    cell = next(c for line in payload["lines"] for c in line["cells"] if c)
    assert cell["cost_basis"] == "quoted"
    assert set(cell["missing_landed_fields"]) >= {"freight", "discount_pct"}
    # Wrapper surfaces each missing field as an unknowns entry — orchestrators
    # can read the gap list without parsing the matrix.
    unknown_reasons = {u["reason"] for u in env["unknowns"]}
    assert "missing_landed_input" in unknown_reasons
    # Read-only specialist: BidLevel inherits eligibility but never writes.
    # The scenario builder here creates compliant checks → eligibility is
    # 'eligible' for each supplier, so human_escalation_required may be
    # False; we only assert it is a bool.
    assert isinstance(env["human_escalation_required"], bool)


# ---- 6. Anomaly flags.list MCP tool contract --------------------------------
#
# Price Intelligence scan is REST-only (write). The MCP server surfaces the
# read-only flags listing + peer stats; the scan endpoint remains the
# authenticated REST path.


def test_anomaly_flags_list_impl_rejects_invalid_uuid():
    env = anomaly_flags_list_impl(None, "not-a-uuid")  # type: ignore[arg-type]
    assert env["status"] == "failed"
    assert env["error"]["code"] == "validation_error"
    assert env["specialist"] == "anomaly.flags"


def test_call_tool_anomaly_flags_without_token_unauthorized_returns_failed_envelope():
    pid = str(uuid4())
    result = asyncio.run(server.call_tool(
        "anomaly.flags.list", {"project_id": pid},
    ))
    structured = result.structured_content
    assert structured["status"] == "failed"
    # No MCP token → the tenant gate denies before any project lookup.
    assert structured["error"]["code"] == "unauthorized"
    assert structured["specialist"] == "anomaly.flags"


def test_anomaly_flags_mcp_preserves_existing_reviewer_decisions(
    db_session, client, v2_buyer_client,
):
    """A reviewer-closed flag must come back through MCP with status set."""
    s = _build_scenario(
        db_session, num_suppliers=3,
        unit_prices=[Decimal("10"), Decimal("10"), Decimal("1000")],
        org_id=v2_buyer_client.buyer_org_id,
    )
    pid = s["project"].id
    # Persist flags via the authenticated REST scan endpoint (write path).
    v2_buyer_client.post(f"/projects/{pid}/anomalies/scan")
    db_session.expire_all()
    flag = db_session.scalars(
        select(AnomalyFlag).where(AnomalyFlag.project_id == pid).limit(1)
    ).first()
    assert flag is not None, "expected at least one anomaly flag"
    flag.status = "reviewed_ok"
    flag.reviewed_by = "Reviewer-A"
    db_session.flush()
    db_session.commit()

    env = anomaly_flags_list_impl(db_session, str(pid))
    assert env["status"] == "ok"
    rows = env["payload"]["flags"]
    assert rows, "flags list should include the persisted row"
    reviewed = next(r for r in rows if r["id"] == str(flag.id))
    assert reviewed["status"] == "reviewed_ok"
    assert reviewed["reviewed_by"] == "Reviewer-A"


# ---- 7. Write-tool absence (read-only policy) -------------------------------
#
# Mutating MCP tools were removed to restore the read-only invariant
# documented at server.py:13–16. Each test here guards one half of that
# contract: tools missing from registration, and no server.call_tool path.


def test_write_tool_names_are_not_registered_on_the_mcp_server():
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert "anomaly.scan.run" not in names
    assert "speccheck.evaluate" not in names


def test_call_tool_write_tools_raise_unknown_tool():
    """Invoking a removed write tool via MCP must fail with 'unknown tool'
    (the SDK's own unknown-tool path), not with any structured envelope —
    these tools no longer exist."""
    for removed in ("anomaly.scan.run", "speccheck.evaluate"):
        with pytest.raises(Exception):  # MCP SDK raises on unknown tool names
            asyncio.run(server.call_tool(removed, {"project_id": str(uuid4())}))


# ---- 8. envelope.evidence[] mapping per tool -------------------------------


def _non_compliant_scenario(db_session, *, num_suppliers=2):
    """Scenario where SpecCheck will write non_compliant rows that gate
    eligibility — exercises evidence on riskgraph, decisions.scores and
    compliance.checks.list in one build."""
    s = _build_scenario(
        db_session, num_suppliers=num_suppliers,
        compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="240V",
        include_compliance_rows=True,
    )
    return s


def test_riskgraph_evidence_lists_compliance_checks_with_real_ids(db_session):
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    env = riskgraph_impl(db_session, str(s["project"].id))
    ev = env["evidence"]
    # One EvidenceRef per unique ComplianceCheck cited by gate_reasons.
    assert len(ev) >= 1
    kinds = {e["kind"] for e in ev}
    assert kinds == {"compliance_check"}
    real_cc_ids = {str(c.id) for c in s["checks"]}
    emitted_ids = {e["source_ref"]["compliance_check_id"] for e in ev}
    assert emitted_ids.issubset(real_cc_ids)
    # Source refs on both sides are the actual dicts the service built —
    # presence check (shape depends on fixture's required/quoted refs).
    sample = ev[0]["source_ref"]
    assert set(sample) >= {
        "compliance_check_id", "boq_item_id", "quote_item_id",
        "attribute", "effective_result",
        "required_source_ref", "quoted_source_ref",
    }


def test_decisionscores_evidence_mirrors_eligibility_gate_reasons(db_session):
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    env = scores_impl(db_session, str(s["project"].id))
    ev = env["evidence"]
    # Gate reasons cite ComplianceChecks; dedup → one entry per unique id.
    assert all(e["kind"] == "compliance_check" for e in ev)
    ids = [e["source_ref"]["compliance_check_id"] for e in ev]
    assert len(ids) == len(set(ids))  # deduplicated
    assert set(ids) <= {str(c.id) for c in s["checks"]}


def test_compliance_checks_list_evidence_targets_actionable_rows_only(db_session):
    """Non-compliant rows must appear in evidence; compliant-without-override
    rows must NOT (keeps the list tight for an orchestrator)."""
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    env = compliance_checks_impl(db_session, str(s["project"].id))
    ev_ids = {e["source_ref"]["compliance_check_id"] for e in env["evidence"]}
    # Every seeded check is non_compliant → every one is decision-bearing.
    assert ev_ids == {str(c.id) for c in s["checks"]}


def test_bidlevel_evidence_covers_decision_bearing_cells_only(db_session):
    """Null freight on a quote → cell demotes to 'quoted' (decision-bearing);
    clean landed cells stay out of evidence."""
    s = _build_scenario(db_session, num_suppliers=2)
    # Blank one quote's freight so its cell is 'quoted'; leave the other
    # at a landed basis (freight/discount/tax all zero in the fixture).
    s["quotes"][0].freight = None
    db_session.flush()

    env = bidlevel_impl(db_session, str(s["project"].id))
    ev = env["evidence"]
    assert ev, "expected evidence for the non-landed cell"
    assert all(e["kind"] == "bidlevel_cell" for e in ev)
    quote_ids = {str(q.id) for q in s["quotes"]}
    boq_id = str(s["boq"].id)
    for e in ev:
        sref = e["source_ref"]
        assert sref["boq_item_id"] == boq_id
        assert sref["quote_item_id"] in quote_ids
        assert sref["cost_basis"] in ("quoted", "uncomputable")
    # The clean landed cell (second supplier) must NOT appear in evidence.
    emitted_quote_ids = {e["source_ref"]["quote_item_id"] for e in ev}
    assert str(s["quotes"][1].id) not in emitted_quote_ids


def test_anomaly_flags_evidence_covers_open_flags_only(db_session, client, v2_buyer_client):
    """Open flags carry evidence with the flag's real ids; reviewer-closed
    flags do NOT appear in evidence."""
    s = _build_scenario(
        db_session, num_suppliers=3,
        unit_prices=[Decimal("10"), Decimal("10"), Decimal("1000")],
        org_id=v2_buyer_client.buyer_org_id,
    )
    pid = s["project"].id
    v2_buyer_client.post(f"/projects/{pid}/anomalies/scan")
    db_session.expire_all()
    flags = db_session.scalars(
        select(AnomalyFlag).where(AnomalyFlag.project_id == pid)
    ).all()
    assert flags, "fixture should produce at least one anomaly flag"

    # Open-flag evidence: before any review, every open flag appears.
    env = anomaly_flags_list_impl(db_session, str(pid))
    ev = env["evidence"]
    assert ev, "expected evidence entries for the open flag(s)"
    assert all(e["kind"] == "anomaly_flag" for e in ev)
    emitted = {e["source_ref"]["flag_id"] for e in ev}
    assert emitted == {str(f.id) for f in flags if f.status == "open"}

    # Reviewer-closed flag must drop from evidence on the next call.
    flags[0].status = "reviewed_ok"
    flags[0].reviewed_by = "Reviewer-A"
    db_session.flush()
    db_session.commit()
    env2 = anomaly_flags_list_impl(db_session, str(pid))
    emitted2 = {e["source_ref"]["flag_id"] for e in env2["evidence"]}
    assert str(flags[0].id) not in emitted2


def test_anomaly_flags_escalation_tracks_open_flags(db_session, client, v2_buyer_client):
    """Populated path (in-process): human_escalation_required is True while
    any flag is open and clears to False once every flag is reviewer-closed
    (server.py:581). Warnings stay [] throughout — open flags are findings,
    not warnings. Runs on the transactional db_session fixture, so the scan's
    writes roll back and no real project data is touched."""
    s = _build_scenario(
        db_session, num_suppliers=3,
        unit_prices=[Decimal("10"), Decimal("10"), Decimal("1000")],
        org_id=v2_buyer_client.buyer_org_id,
    )
    pid = s["project"].id
    v2_buyer_client.post(f"/projects/{pid}/anomalies/scan")
    db_session.expire_all()
    flags = db_session.scalars(
        select(AnomalyFlag).where(AnomalyFlag.project_id == pid)
    ).all()
    assert any(f.status == "open" for f in flags), "fixture needs an open flag"

    env_open = anomaly_flags_list_impl(db_session, str(pid))
    assert env_open["status"] == "ok"
    assert env_open["payload"]["flags"], "populated path should return flags"
    assert env_open["human_escalation_required"] is True
    assert env_open["warnings"] == []

    # Close every open flag → escalation must clear, warnings stay empty.
    for f in flags:
        f.status = "reviewed_ok"
        f.reviewed_by = "Reviewer-A"
    db_session.flush()
    db_session.commit()
    env_closed = anomaly_flags_list_impl(db_session, str(pid))
    assert env_closed["human_escalation_required"] is False
    assert env_closed["warnings"] == []


def test_evidence_preserves_original_source_refs(db_session):
    """Sanity: the service's own source_ref dicts round-trip unchanged
    through envelope.evidence[]."""
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    # Give the ComplianceCheck rows distinctive source_refs we can spot.
    marker = {"dataset": "unit_test_marker.json", "line_no": 99}
    for c in s["checks"]:
        c.required_source_ref = marker
    db_session.flush()
    env = compliance_checks_impl(db_session, str(s["project"].id))
    ev = env["evidence"]
    assert ev
    assert all(e["source_ref"]["required_source_ref"] == marker for e in ev)


def test_riskgraph_evidence_emits_data_gap_for_quote_parse_warnings(db_session):
    """Mutate an existing QuoteItem to carry parse warnings → RiskGraph's
    data_gaps bucket fires → envelope.evidence[] gets a genuine data_gap ref
    whose source_ref carries only real fields (quote_item_id + warnings).
    No synthetic project evidence is added."""
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    target = s["quotes"][0]
    target.warnings = ["non_standard_unit:Job"]
    target.source_ref = {"line_no": 1, "page_no": 1, "raw_text": "unit test raw"}
    db_session.flush()

    env = riskgraph_impl(db_session, str(s["project"].id))
    data_gap_refs = [e for e in env["evidence"] if e["kind"] == "data_gap"]
    assert len(data_gap_refs) == 1, (
        f"expected exactly one data_gap ref, got {len(data_gap_refs)} "
        f"(all kinds: {[e['kind'] for e in env['evidence']]})"
    )
    ref = data_gap_refs[0]
    sref = ref["source_ref"]
    # Real identifiers + warning text preserved; nothing fabricated.
    assert sref["quote_item_id"] == str(target.id)
    assert sref["warnings"] == ["non_standard_unit:Job"]
    assert sref["source_ref"] == {
        "line_no": 1, "page_no": 1, "raw_text": "unit test raw",
    }
    assert ref["label"] == "data_gap:non_standard_unit:Job"
    # Other quotes without warnings must NOT produce extra data_gap refs.
    other_ids = {str(q.id) for q in s["quotes"] if q.id != target.id}
    assert all(
        sref["quote_item_id"] not in other_ids for sref in [
            e["source_ref"] for e in data_gap_refs
        ]
    )


def test_bidlevel_evidence_emits_cell_with_uncomparable_reasons(db_session):
    """Flip a confirmed match's `unit_mismatch` to True → BidLevel marks
    the cell uncomparable with reason 'unit_mismatch' and cost_basis
    'uncomputable'. envelope.evidence[] must list that cell and preserve
    its real ids + uncomparable_reasons + source_ref — nothing fabricated."""
    s = _build_scenario(db_session, num_suppliers=2)
    bad = s["matches"][0]
    bad.unit_mismatch = True
    db_session.flush()

    env = bidlevel_impl(db_session, str(s["project"].id))
    cell_refs = [e for e in env["evidence"] if e["kind"] == "bidlevel_cell"]
    uncomparable_refs = [
        e for e in cell_refs
        if e["source_ref"]["uncomparable_reasons"]
    ]
    assert len(uncomparable_refs) == 1, (
        f"expected one uncomparable bidlevel_cell ref, got "
        f"{len(uncomparable_refs)} (all cell refs: "
        f"{[e['source_ref']['uncomparable_reasons'] for e in cell_refs]})"
    )
    sref = uncomparable_refs[0]["source_ref"]
    # Real id round-trip from the mutated match's quote.
    assert sref["boq_item_id"] == str(s["boq"].id)
    assert sref["quote_item_id"] == str(bad.quote_item_id)
    assert sref["item_match_id"] == str(bad.id)
    assert sref["match_status"] == "confirmed"
    assert sref["cost_basis"] == "uncomputable"
    assert "unit_mismatch" in sref["uncomparable_reasons"]
    # The second supplier's clean landed cell must NOT be in evidence.
    clean_quote_id = str(s["matches"][1].quote_item_id)
    assert all(
        e["source_ref"]["quote_item_id"] != clean_quote_id
        for e in uncomparable_refs
    )


# ---- 9. envelope.warnings propagation per tool -----------------------------


def test_riskgraph_warnings_mirror_project_warnings(db_session):
    """RiskGraph propagates project_warnings verbatim. Trigger: a QuoteItem
    with supplier_id=NULL → service emits 'unlinked_quote_items_in_project'."""
    s = _build_scenario(db_session, num_suppliers=2)
    s["quotes"][0].supplier_id = None
    db_session.flush()
    env = riskgraph_impl(db_session, str(s["project"].id))
    assert "unlinked_quote_items_in_project" in env["warnings"]
    # Exactly the project_warnings list, no invention.
    assert env["warnings"] == env["payload"]["project_warnings"]


def test_riskgraph_warnings_empty_on_clean_project(db_session):
    s = _build_scenario(db_session, num_suppliers=2)
    env = riskgraph_impl(db_session, str(s["project"].id))
    assert env["warnings"] == []


def test_decisionscores_warnings_surface_uncomputable_reason(db_session):
    """DecisionTrace emits cost_basis_detail.reason when cost_basis is
    uncomputable; the wrapper lifts it into envelope.warnings as a
    structured string. No supplier means 'no_eligible_suppliers'."""
    s = _build_scenario(
        db_session, num_suppliers=1, compliance_result="non_compliant",
        boq_voltage="415V", quote_voltage="240V",
    )
    env = scores_impl(db_session, str(s["project"].id))
    assert env["payload"]["cost_basis"] == "uncomputable"
    assert any(
        w.startswith("cost_basis_uncomputable:") for w in env["warnings"]
    )
    # Reason text is passthrough from the service (not fabricated).
    reason = env["payload"]["cost_basis_detail"]["reason"]
    assert f"cost_basis_uncomputable:{reason}" in env["warnings"]


def test_decisionscores_warnings_empty_when_scoreable(db_session):
    s = _build_scenario(db_session, num_suppliers=2)
    env = scores_impl(db_session, str(s["project"].id))
    # Scoreable project → cost_basis != 'uncomputable' → no warning.
    assert env["payload"]["cost_basis"] != "uncomputable"
    assert env["warnings"] == []


def test_bidlevel_warnings_passthrough_matches_payload_exactly(db_session):
    """Pin the real contract: envelope.warnings mirrors payload.warnings
    byte-for-byte, with NO duplication or invention.

    `BidLevelResponse.warnings` is a top-level list the service always
    returns `[]` today (see services/bidlevel.py:235 — it's a reserved
    channel). Cross-currency and other per-row warnings live on
    `row.warnings` instead. Scenario: force cross-currency on a line so
    `row.warnings` fires; assert `payload.warnings == []` AND
    `env["warnings"] == payload.warnings`. This is the honest state of
    the contract — a populated top-level propagation case cannot be
    exercised without a service-side change (out of scope here)."""
    s = _build_scenario(db_session, num_suppliers=2)
    s["quotes"][1].currency = "EUR"
    db_session.flush()
    env = bidlevel_impl(db_session, str(s["project"].id))

    # Envelope is a verbatim pass-through of the payload's top-level list.
    assert env["warnings"] == env["payload"]["warnings"]
    # Today that list is empty by service contract.
    assert env["payload"]["warnings"] == []
    # Row-level warning DID fire, confirming the scenario actually triggered
    # the cross-currency path — the warning just doesn't propagate to the
    # top-level list.
    row_warnings = [w for row in env["payload"]["lines"] for w in row["warnings"]]
    assert any(w.startswith("cross_currency_in_line:") for w in row_warnings), (
        "fixture did not trigger a row-level cross-currency warning; "
        "the test's trigger condition no longer holds"
    )


def test_bidlevel_warnings_empty_on_clean_project(db_session):
    s = _build_scenario(db_session, num_suppliers=1)
    env = bidlevel_impl(db_session, str(s["project"].id))
    assert env["warnings"] == []


def test_compliance_checks_list_has_no_warning_source(db_session):
    """ComplianceCheckListResult carries no project-level warnings by
    contract — findings live in `checks[]`, not in a warnings list.
    envelope.warnings is always [] here. Documented behaviour.

    Covers both the populated case (non-compliant checks present) and the
    clean case (same project, after removing the checks so the list query
    returns zero rows)."""
    s = _non_compliant_scenario(db_session, num_suppliers=2)
    env = compliance_checks_impl(db_session, str(s["project"].id))
    assert env["warnings"] == []
    # Clean case within the same project: drop the compliance rows.
    for c in s["checks"]:
        db_session.delete(c)
    db_session.flush()
    env_clean = compliance_checks_impl(db_session, str(s["project"].id))
    assert env_clean["payload"]["checks"] == []
    assert env_clean["warnings"] == []


def test_anomaly_flags_list_has_no_warning_source(db_session, client, v2_buyer_client):
    """AnomalyFlagListResult carries no project-level warnings — open flags
    are findings (surfaced in evidence + human_escalation_required), not
    warnings. envelope.warnings is always []. Documented behaviour.

    Covers both the clean case (no flags persisted yet) and the populated
    case (flags present after a scan) on a single scenario."""
    s = _build_scenario(
        db_session, num_suppliers=3,
        unit_prices=[Decimal("10"), Decimal("10"), Decimal("1000")],
        org_id=v2_buyer_client.buyer_org_id,
    )
    pid = s["project"].id
    # Clean case first — before any scan.
    env_clean = anomaly_flags_list_impl(db_session, str(pid))
    assert env_clean["payload"]["flags"] == []
    assert env_clean["warnings"] == []
    # Populated case — scan persists ≥1 flag.
    v2_buyer_client.post(f"/projects/{pid}/anomalies/scan")
    env = anomaly_flags_list_impl(db_session, str(pid))
    assert env["payload"]["flags"], "scan should persist at least one flag"
    assert env["warnings"] == []


def test_bidlevel_impl_handles_internal_errors_as_failed_envelope(
    db_session, monkeypatch,
):
    # If compute_bidlevel raises, the wrapper must surface a SAFE INTERNAL_ERROR
    # — raw exc text must not reach the caller (now routed through
    # _internal_error; previously inlined str(exc), which leaked).
    import sys

    s = _build_scenario(db_session, num_suppliers=1)

    def boom(_db, _pid):
        raise RuntimeError(_SECRET_MARKER)

    # `app.mcp.server` resolves as an attribute to the MCPServer instance via
    # app/mcp/__init__.py. The submodule still lives in sys.modules — patch
    # there so compute_bidlevel (imported at module import time) is replaced.
    mcp_module = sys.modules["app.mcp.server"]
    monkeypatch.setattr(mcp_module, "compute_bidlevel", boom)
    env = bidlevel_impl(db_session, str(s["project"].id))
    _assert_safe_internal_error(env, "bidlevel")


def test_anomaly_flags_impl_handles_internal_errors_as_failed_envelope(
    db_session, monkeypatch,
):
    import sys

    s = _build_scenario(db_session, num_suppliers=1)

    def boom(_pid, _db):  # _list_anomaly_flags_rest signature (project_id, db)
        raise RuntimeError(_SECRET_MARKER)

    monkeypatch.setattr(
        sys.modules["app.mcp.server"], "_list_anomaly_flags_rest", boom,
    )
    env = anomaly_flags_list_impl(db_session, str(s["project"].id))
    _assert_safe_internal_error(env, "anomaly.flags")


# ---- 8. Internal-error wrap for riskgraph / scores / compliance -------------
#
# The three read-only service wrappers (unlike bidlevel/anomaly, which
# already wrap) used to propagate unexpected exceptions to the MCP
# transport. They now return a structured INTERNAL_ERROR envelope with a
# SAFE GENERIC message — the raw exc goes to the module logger, never to
# the caller. See server.py::_internal_error and task spec §3.

_SECRET_MARKER = "boom-secret-dbpass://user:leak@host/db"


def _assert_safe_internal_error(env: dict[str, Any], specialist: str) -> None:
    assert env["status"] == "failed"
    assert env["error"]["code"] == "internal_error"
    assert env["specialist"] == specialist
    assert env["envelope_version"] == "1.0"
    # Message is generic — no raw exc content, no SQL/URL fragments.
    msg = env["error"]["message"]
    assert _SECRET_MARKER not in msg, f"raw exc leaked into message: {msg!r}"
    assert "://" not in msg and "password" not in msg.lower()


def test_riskgraph_impl_handles_internal_errors_as_failed_envelope(
    db_session, monkeypatch,
):
    import sys

    s = _build_scenario(db_session, num_suppliers=1)

    def boom(_db, _pid):
        raise RuntimeError(_SECRET_MARKER)

    monkeypatch.setattr(
        sys.modules["app.mcp.server"], "compute_project_risks", boom,
    )
    env = riskgraph_impl(db_session, str(s["project"].id))
    _assert_safe_internal_error(env, "riskgraph")


def test_scores_impl_handles_internal_errors_as_failed_envelope(
    db_session, monkeypatch,
):
    import sys

    s = _build_scenario(db_session, num_suppliers=1)

    def boom(_db, _pid, _risks=None):
        raise RuntimeError(_SECRET_MARKER)

    # scores_impl calls compute_project_risks then compute_project_scores;
    # patch the second so the risks path still exercises normally.
    monkeypatch.setattr(
        sys.modules["app.mcp.server"], "compute_project_scores", boom,
    )
    env = scores_impl(db_session, str(s["project"].id))
    _assert_safe_internal_error(env, "decisions.scores")


def test_compliance_impl_handles_internal_errors_as_failed_envelope(
    db_session, monkeypatch,
):
    s = _build_scenario(db_session, num_suppliers=1)

    # The compliance impl does its own `db.scalars(...)` — patch db.scalars
    # to raise once we're past the Project lookup. Using a wrapper so the
    # Project.get() call above still succeeds.
    real_scalars = db_session.scalars
    original = {"called": False}

    def failing_scalars(stmt, *a, **kw):
        if not original["called"]:
            original["called"] = True
            raise RuntimeError(_SECRET_MARKER)
        return real_scalars(stmt, *a, **kw)

    monkeypatch.setattr(db_session, "scalars", failing_scalars)
    env = compliance_checks_impl(db_session, str(s["project"].id))
    _assert_safe_internal_error(env, "compliance.checks")


def test_internal_error_preserves_validation_and_not_found_paths(db_session):
    """Validation and project_not_found must NOT be swallowed into
    internal_error — the wrap starts AFTER those checks."""
    # Invalid UUID → validation_error, not internal_error.
    for impl in (riskgraph_impl, scores_impl, compliance_checks_impl):
        env = impl(db_session, "not-a-uuid")
        assert env["error"]["code"] == "validation_error"
    # Valid UUID, missing project → project_not_found, not internal_error.
    pid = str(uuid4())
    for impl in (riskgraph_impl, scores_impl, compliance_checks_impl):
        env = impl(db_session, pid)
        assert env["error"]["code"] == "project_not_found"
