"""Tests for the three post-review follow-ups (Issues I, II, III).

All DB-free — the full-suite DB-integration path remains blocked on
migration ``20261122_0006``, which is deliberately not applied in this task.
"""

from __future__ import annotations

from app.main import app
from app.schemas.review import IDENTITY_VERIFIED, ComplianceOverrideCreate


# ---- Issue I — shared IDENTITY_VERIFIED constant ----------------------------


def test_identity_verified_is_shared_and_false():
    # Single source of truth; both endpoints must import from here.
    assert IDENTITY_VERIFIED is False


def test_both_endpoints_reference_the_same_identity_constant():
    from app.api import reviews as reviews_api
    from app.api import speccheck as speccheck_api

    assert reviews_api.IDENTITY_VERIFIED is IDENTITY_VERIFIED
    assert speccheck_api.IDENTITY_VERIFIED is IDENTITY_VERIFIED


# ---- Issue II — OpenAPI documents both 200 and 201 --------------------------


def test_review_post_openapi_advertises_201_and_200():
    schema = app.openapi()
    path = "/projects/{project_id}/suppliers/{supplier_id}/review"
    responses = schema["paths"][path]["post"]["responses"]
    assert "201" in responses, "create status must be documented"
    assert "200" in responses, "supersede status must be documented"
    assert "ReviewCreateResponse" in responses["201"]["content"]["application/json"]["schema"]["$ref"]
    assert "ReviewCreateResponse" in responses["200"]["content"]["application/json"]["schema"]["$ref"]


# ---- Issue III — notes preservation via model_fields_set --------------------


def test_notes_field_is_marked_set_when_explicitly_null():
    body = ComplianceOverrideCreate(
        override_result="compliant",
        reviewer="Gyan",
        notes=None,
    )
    assert "notes" in body.model_fields_set


def test_notes_field_is_not_marked_set_when_absent():
    body = ComplianceOverrideCreate(
        override_result="compliant",
        reviewer="Gyan",
    )
    assert "notes" not in body.model_fields_set


def test_notes_field_is_marked_set_when_provided_as_text():
    body = ComplianceOverrideCreate(
        override_result="compliant",
        reviewer="Gyan",
        notes="override rationale",
    )
    assert "notes" in body.model_fields_set
    assert body.notes == "override rationale"


def test_notes_field_is_marked_set_when_json_null_parsed():
    """Parsing from JSON-like dict mirrors how FastAPI deserialises the body."""
    body = ComplianceOverrideCreate.model_validate(
        {"override_result": "compliant", "reviewer": "Gyan", "notes": None}
    )
    assert "notes" in body.model_fields_set


def test_notes_field_is_not_marked_set_when_absent_in_json():
    body = ComplianceOverrideCreate.model_validate(
        {"override_result": "compliant", "reviewer": "Gyan"}
    )
    assert "notes" not in body.model_fields_set
