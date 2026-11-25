"""Shared envelope contract tests (no DB).

Guards the shape every specialist must emit. Any change here must be
intentional and reflected in docs/KAYA_CHALLENGE.md §4B.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.schemas.envelope import (
    ENVELOPE_VERSION,
    Envelope,
    EnvelopeStatus,
    ErrorCode,
    ErrorDetail,
    EvidenceRef,
    ModelInfo,
    Provenance,
    UnknownField,
)


def _provenance(project_id: UUID | None = None) -> Provenance:
    return Provenance(project_id=project_id, created_at=datetime.now(timezone.utc))


def test_envelope_version_string_is_frozen_at_1_0():
    # Kaya §4B — every reader must be able to gate on this.
    assert ENVELOPE_VERSION == "1.0"


def test_minimal_envelope_serialises_with_required_fields():
    env: Envelope[dict] = Envelope(
        specialist="example",
        status=EnvelopeStatus.OK,
        provenance=_provenance(uuid4()),
        disclaimer="x",
        model_info=ModelInfo(latency_ms=0),
    )
    dumped = env.model_dump(mode="json")
    for key in (
        "envelope_version",
        "specialist",
        "specialist_version",
        "run_id",
        "status",
        "evidence",
        "warnings",
        "unknowns",
        "human_escalation_required",
        "model_info",
        "provenance",
        "disclaimer",
    ):
        assert key in dumped
    assert dumped["envelope_version"] == "1.0"
    assert dumped["status"] == "ok"
    assert dumped["human_escalation_required"] is False
    assert dumped["evidence"] == []
    assert dumped["warnings"] == []
    assert dumped["unknowns"] == []


def test_envelope_rejects_unknown_status_value():
    with pytest.raises(ValidationError):
        Envelope(
            specialist="x",
            status="not-a-status",  # type: ignore[arg-type]
            provenance=_provenance(),
            disclaimer="x",
        )


def test_error_code_vocabulary_matches_slice5_contract():
    # Slice 5 contract — grep-able for downstream clients.
    assert {c.value for c in ErrorCode} == {
        "project_not_found",
        "supplier_not_found",
        "unauthorized",
        "internal_error",
        "validation_error",
    }


def test_error_envelope_carries_code_and_message():
    env: Envelope[dict] = Envelope(
        specialist="example",
        status=EnvelopeStatus.FAILED,
        error=ErrorDetail(
            code=ErrorCode.PROJECT_NOT_FOUND, message="not found",
        ),
        provenance=_provenance(),
        disclaimer="x",
        model_info=ModelInfo(latency_ms=1),
    )
    dumped = env.model_dump(mode="json")
    assert dumped["status"] == "failed"
    assert dumped["error"]["code"] == "project_not_found"
    assert dumped["error"]["message"] == "not found"


def test_model_info_default_for_deterministic_tools_is_slice5_contract():
    mi = ModelInfo(latency_ms=12)
    dumped = mi.model_dump(mode="json")
    # Deterministic specialists must use these exact defaults.
    assert dumped == {
        "provider": None,
        "model": None,
        "local": True,
        "approx_cost_usd": "0.00",
        "latency_ms": 12,
    }


def test_model_info_latency_ms_is_required_integer():
    with pytest.raises(ValidationError):
        ModelInfo()  # type: ignore[call-arg]
    mi = ModelInfo(latency_ms=0)
    assert isinstance(mi.latency_ms, int)


def test_approx_cost_usd_is_decimal():
    mi = ModelInfo(latency_ms=5)
    assert isinstance(mi.approx_cost_usd, Decimal)
    assert mi.approx_cost_usd == Decimal("0.00")


def test_evidence_ref_shape():
    ref = EvidenceRef(
        kind="compliance_check",
        source_ref={"document_id": "d1", "page_no": 3, "line_no": 7},
        label="MCCB 100A row 7",
    )
    assert ref.model_dump(mode="json") == {
        "kind": "compliance_check",
        "source_ref": {"document_id": "d1", "page_no": 3, "line_no": 7},
        "label": "MCCB 100A row 7",
    }


def test_unknown_field_shape():
    u = UnknownField(field_name="voltage", reason="no_authoritative_match")
    assert u.model_dump(mode="json") == {
        "field_name": "voltage",
        "reason": "no_authoritative_match",
    }


def test_generic_payload_preserves_pydantic_model_shape():
    from pydantic import BaseModel

    class Payload(BaseModel):
        value: Decimal | None
        note: str

    env: Envelope[Payload] = Envelope(
        specialist="example",
        status=EnvelopeStatus.OK,
        provenance=_provenance(),
        disclaimer="x",
        model_info=ModelInfo(latency_ms=2),
        payload=Payload(value=None, note="unknown"),
    )
    dumped = env.model_dump(mode="json")
    # 'value: None' survives serialisation — not silently coerced to 0.
    assert dumped["payload"] == {"value": None, "note": "unknown"}


def test_run_id_is_unique_per_envelope():
    a = Envelope(
        specialist="x", status=EnvelopeStatus.OK,
        provenance=_provenance(), disclaimer="x",
        model_info=ModelInfo(latency_ms=0),
    )
    b = Envelope(
        specialist="x", status=EnvelopeStatus.OK,
        provenance=_provenance(), disclaimer="x",
        model_info=ModelInfo(latency_ms=0),
    )
    assert a.run_id != b.run_id
