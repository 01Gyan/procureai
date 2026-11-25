"""Unit tests for Task 8 cleanup items (DB-free).

Covers the ``effective_result`` property and the ``ComplianceOverrideCreate``
schema's nullable fields. The Speccheck preservation-key swap is exercised
end-to-end once migration ``20261122_0006`` is applied — this file keeps the
pure, migration-free checks.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.compliance_check import ComplianceCheck
from app.schemas.review import (
    ComplianceOverrideCreate,
    ComplianceOverrideResponse,
    REVIEW_IDENTITY_WARNING,
)


def _check(result: str, override: str | None) -> ComplianceCheck:
    return ComplianceCheck(
        id=uuid4(),
        item_match_id=uuid4(),
        boq_item_id=uuid4(),
        quote_item_id=uuid4(),
        attribute="voltage",
        required_value="x",
        quoted_value="x",
        result=result,
        reason="ok",
        mandatory=True,
        provisional=False,
        override_result=override,
    )


# ---- effective_result property (Issue 6 — promote the helper) ----------------


def test_effective_result_returns_override_when_set():
    c = _check(result="non_compliant", override="compliant")
    assert c.effective_result == "compliant"


def test_effective_result_falls_back_to_automated_when_override_none():
    c = _check(result="non_compliant", override=None)
    assert c.effective_result == "non_compliant"


def test_effective_result_treats_unknown_override_as_authoritative():
    c = _check(result="compliant", override="unknown")
    assert c.effective_result == "unknown"


# ---- ComplianceOverrideCreate nullability (Issue 3 — clearing) ---------------


def test_override_create_accepts_null_override_result():
    """Clearing an override: send override_result=null."""
    body = ComplianceOverrideCreate(
        override_result=None,
        reviewer="Gyan",
        override_reason=None,
        notes=None,
    )
    assert body.override_result is None
    assert body.notes is None


def test_override_create_accepts_null_notes_for_clearing():
    """Notes-clearing must be representable; the endpoint assigns it verbatim."""
    body = ComplianceOverrideCreate(
        override_result="compliant",
        reviewer="Gyan",
        notes=None,
    )
    assert body.notes is None


def test_override_create_rejects_invalid_override_result():
    with pytest.raises(ValidationError):
        ComplianceOverrideCreate(
            override_result="bogus",  # type: ignore[arg-type]
            reviewer="Gyan",
        )


def test_override_create_rejects_empty_reviewer():
    with pytest.raises(ValidationError):
        ComplianceOverrideCreate(
            override_result="compliant",
            reviewer="",
        )


# ---- ComplianceOverrideResponse identity_verified default (Issue 7) ---------


def test_override_response_defaults_identity_verified_false_and_carries_warning():
    resp = ComplianceOverrideResponse(
        id=uuid4(),
        project_id=uuid4(),
        attribute="voltage",
        result="non_compliant",
        override_result="compliant",
        effective_result="compliant",
        override_reason="reviewed datasheet rev B",
        reviewed_by="Gyan",
        reviewed_at=None,
        notes=None,
    )
    assert resp.identity_verified is False
    assert resp.identity_warning == REVIEW_IDENTITY_WARNING
