"""B04 BOQ validation — pure service + endpoint-handler tests (no DB).

The validator is a pure function; the endpoint is exercised with stub db /
tenant objects (no real connection — runs under the sentinel DATABASE_URL).
"""

from __future__ import annotations

import types
import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api import read_v2
from app.security.tenant_auth import TenantContext
from app.services.boq_validation import (
    BLOCKING,
    CONF_HIGH,
    CONF_LOW,
    CONF_MEDIUM,
    STATUS_OK,
    STATUS_REVIEW,
    WARNING,
    BoqLineFacts,
    validate_boq,
)


def _line(**over) -> BoqLineFacts:
    base = dict(
        boq_item_id=str(uuid.uuid4()), line_no=1, item_code="C-1",
        description="MCB 63A", quantity=Decimal("10"), unit="nos",
        source_ref={"page_no": 2, "line_no": 5}, warnings=[], attributes=None,
    )
    base.update(over)
    return BoqLineFacts(**base)  # type: ignore[arg-type]


def _codes(item):
    return {f.code for f in item.findings}


# ---- pure validator ------------------------------------------------------


def test_clean_line_is_auto_accepted_high_confidence():
    rep = validate_boq("p", [_line()])
    it = rep.items[0]
    assert it.status == STATUS_OK and it.confidence == CONF_HIGH
    assert it.auto_accept is True and it.findings == []
    assert rep.auto_accepted == 1 and rep.needs_review == 0


def test_missing_mandatory_fields_block_and_route_to_review():
    rep = validate_boq("p", [_line(description=" ", quantity=None, unit="")])
    it = rep.items[0]
    assert it.status == STATUS_REVIEW and it.confidence == CONF_LOW and it.auto_accept is False
    assert {"missing_description", "missing_quantity"} <= _codes(it)
    assert any(f.severity == BLOCKING for f in it.findings)


def test_parser_malformed_quantity_is_surfaced_as_blocking():
    it = validate_boq("p", [_line(quantity=None, warnings=["non_numeric_quantity:ABC"])]).items[0]
    mal = [f for f in it.findings if f.code == "malformed_quantity"]
    assert mal and mal[0].severity == BLOCKING and mal[0].detail == "ABC"
    # it must NOT also emit a plain missing_quantity (already explained by malformed)
    assert "missing_quantity" not in _codes(it)


def test_missing_unit_is_warning_only_medium_confidence():
    it = validate_boq("p", [_line(unit=None)]).items[0]
    assert _codes(it) == {"missing_unit"}
    assert it.confidence == CONF_MEDIUM and it.status == STATUS_REVIEW


def test_missing_mandatory_attribute_is_incomplete_requirement():
    attrs = {"attributes": {"voltage": "415V", "ip_rating": ""}, "mandatory": ["voltage", "ip_rating"]}
    it = validate_boq("p", [_line(attributes=attrs)]).items[0]
    inc = [f for f in it.findings if f.code == "incomplete_requirement"]
    assert inc and inc[0].severity == BLOCKING and inc[0].detail == "ip_rating"


def test_placeholder_specification_is_ambiguous_warning():
    attrs = {"attributes": {"finish": "TBD"}, "mandatory": []}
    it = validate_boq("p", [_line(attributes=attrs)]).items[0]
    amb = [f for f in it.findings if f.code == "ambiguous_specification"]
    assert amb and amb[0].severity == WARNING


def test_duplicate_items_flagged_on_every_line():
    a = _line(boq_item_id="a", line_no=1, item_code="C-9")
    b = _line(boq_item_id="b", line_no=2, item_code="C-9")
    rep = validate_boq("p", [a, b])
    for it in rep.items:
        assert "duplicate_item" in _codes(it)


def test_conflicting_quantity_is_blocking_and_never_resolved():
    a = _line(boq_item_id="a", line_no=1, item_code="C-9", quantity=Decimal("10"))
    b = _line(boq_item_id="b", line_no=2, item_code="C-9", quantity=Decimal("25"))
    rep = validate_boq("p", [a, b])
    for it in rep.items:
        conf = [f for f in it.findings if f.code == "conflicting_quantity"]
        assert conf and conf[0].severity == BLOCKING
        # both conflicting values are reported; no single resolved value
        assert set(conf[0].detail) == {"10", "25"}
        assert it.auto_accept is False


def test_conflicting_unit_is_blocking():
    a = _line(boq_item_id="a", line_no=1, item_code="C-9", unit="nos")
    b = _line(boq_item_id="b", line_no=2, item_code="C-9", unit="m")
    rep = validate_boq("p", [a, b])
    assert all("conflicting_unit" in _codes(it) for it in rep.items)


def test_missing_source_evidence_is_warning():
    it = validate_boq("p", [_line(source_ref=None)]).items[0]
    assert "no_source_evidence" in _codes(it) and it.has_source_evidence is False
    assert it.confidence == CONF_MEDIUM


def test_empty_project_reports_no_lines():
    rep = validate_boq("p", [])
    assert rep.total_items == 0
    assert any(f.code == "no_boq_lines" for f in rep.project_findings)


# ---- endpoint handler (stub db / tenant) ---------------------------------


ORG = uuid.uuid4()


def _row(**over):
    base = dict(id=uuid.uuid4(), line_no=1, item_code="C-1", description="MCB",
                quantity=Decimal("10"), unit="nos", source_ref={"page_no": 1},
                warnings=[], attributes=None)
    base.update(over)
    return types.SimpleNamespace(**base)


class _Scalars:
    def __init__(self, rows): self._rows = rows
    def all(self): return self._rows


class _DB:
    def __init__(self, project, rows): self._p, self._rows = project, rows
    def get(self, _model, _pk): return self._p
    def scalars(self, _stmt): return _Scalars(self._rows)


def _tenant(org=ORG):
    return TenantContext(organization_id=org, organization_kind="buyer", user_id=uuid.uuid4(), role="procurement_officer")


def test_endpoint_maps_report_and_counts():
    pid = uuid.uuid4()
    project = types.SimpleNamespace(id=pid, organization_id=ORG)
    rows = [_row(line_no=1, item_code="C-1"), _row(line_no=2, item_code="C-2", description="", quantity=None, unit="")]
    resp = read_v2.validate_project_boq_v2(pid, tenant=_tenant(), db=_DB(project, rows))
    assert resp.total_items == 2 and resp.auto_accepted == 1 and resp.needs_review == 1
    flagged = [i for i in resp.items if i.status == "review"][0]
    assert any(f.severity == "blocking" for f in flagged.findings)


def test_endpoint_cross_tenant_is_404():
    pid = uuid.uuid4()
    project = types.SimpleNamespace(id=pid, organization_id=uuid.uuid4())  # different org
    with pytest.raises(HTTPException) as exc:
        read_v2.validate_project_boq_v2(pid, tenant=_tenant(), db=_DB(project, []))
    assert exc.value.status_code == 404
