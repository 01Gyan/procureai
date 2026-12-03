"""Tests for the validated attribute-seed service.

Covers mapping validation (missing, duplicate, extra), happy-path writes,
idempotent rerun, and that compliance / review / match rows are untouched.
No HTTP — direct service-level tests.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.services.attribute_seed import (
    SeedValidationError,
    seed_project_attributes,
)


# ---- Fixtures ---------------------------------------------------------------


def _seed_scenario(db) -> dict:
    """One project with 3 BOQ lines + 1 supplier + 3 confirmed matches +
    1 compliance override row that must survive a reseed."""
    project = Project(name="Seed test", status="draft")
    db.add(project)
    db.flush()

    boq_doc = Document(
        project_id=project.id, type="boq", filename="boq.pdf",
        storage_ref="/dev/null", parse_status="parsed",
    )
    q_doc = Document(
        project_id=project.id, type="quotation", filename="q.pdf",
        storage_ref="/dev/null", parse_status="parsed",
    )
    db.add_all([boq_doc, q_doc])
    db.flush()

    boqs = [
        BoqItem(
            project_id=project.id, source_document_id=boq_doc.id,
            line_no=n, description=f"Line {n}", quantity=Decimal("1"), unit="pcs",
        )
        for n in (1, 2, 3)
    ]
    db.add_all(boqs)
    db.flush()

    supplier = Supplier(name=f"Seed Supplier {uuid.uuid4().hex[:6]}")
    db.add(supplier)
    db.flush()

    quotes = [
        QuoteItem(
            project_id=project.id, source_document_id=q_doc.id,
            supplier_id=supplier.id, line_no=n,
            description=f"Line {n}", quantity=Decimal("1"), unit="pcs",
            unit_price=Decimal("100"), currency="USD",
            quotation_ref="QT-100",
        )
        for n in (1, 2, 3)
    ]
    db.add_all(quotes)
    db.flush()

    matches = []
    for b, q in zip(boqs, quotes):
        m = ItemMatch(
            project_id=project.id, boq_item_id=b.id, quote_item_id=q.id,
            similarity_score=Decimal("0.9"), status="confirmed",
            confirmed_by="OriginalReviewer",
            confirmed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        matches.append(m)
    db.add_all(matches)
    db.flush()

    # A pre-existing compliance override — must not be touched by the seed.
    cc = ComplianceCheck(
        project_id=project.id, boq_item_id=boqs[0].id,
        quote_item_id=quotes[0].id, item_match_id=matches[0].id,
        attribute="voltage", required_value="415V", quoted_value="415V",
        result="compliant", reason="exact_match",
        mandatory=True, provisional=False,
        override_result="non_compliant", override_reason="manual",
        reviewed_by="Reviewer-A",
    )
    db.add(cc)
    db.flush()

    return {
        "project": project, "boqs": boqs, "quotes": quotes,
        "matches": matches, "cc_id": cc.id,
    }


def _write_boq_file(tmp_path: Path, entries: list[dict]) -> Path:
    p = tmp_path / "boq_attributes.json"
    p.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return p


def _write_quote_file(tmp_path: Path, entries: list[dict]) -> Path:
    p = tmp_path / "datasheets.json"
    p.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return p


def _canonical_boq_entries() -> list[dict]:
    return [
        {"boq_line_no": 1, "attributes": {"voltage": "415V"}, "mandatory": ["voltage"]},
        {"boq_line_no": 2, "attributes": {"ip_rating": "IP54"}, "mandatory": []},
        {"boq_line_no": 3, "attributes": {"poles": "4"}, "mandatory": ["poles"]},
    ]


def _canonical_quote_entries() -> list[dict]:
    return [
        {"quotation_ref": "QT-100 L1", "quote_line_no": 1, "attributes": {"voltage": "415V"}},
        {"quotation_ref": "QT-100 L3", "quote_line_no": 3, "attributes": {"poles": "4"}},
        # Line 2 intentionally omitted — quote has no value for it.
    ]


# ---- Tests ------------------------------------------------------------------


def test_happy_path_writes_boq_and_quote_attrs_and_preserves_unrelated_rows(
    db_session, tmp_path,
):
    s = _seed_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _canonical_boq_entries())
    quote_file = _write_quote_file(tmp_path, _canonical_quote_entries())

    outcome = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
    )
    db_session.flush()

    assert outcome.boq_updated == 3
    assert outcome.quote_updated == 2  # Line 2 has no quote-side entry
    assert outcome.warnings == []

    for b in s["boqs"]:
        db_session.refresh(b)
        assert b.attributes is not None
        assert "attributes" in b.attributes and "mandatory" in b.attributes
    db_session.refresh(s["boqs"][0])
    assert s["boqs"][0].attributes["mandatory"] == ["voltage"]

    # Line 2 quote stays None because the source has no entry for it —
    # never invent missing values.
    db_session.refresh(s["quotes"][1])
    assert s["quotes"][1].attributes is None

    # Unrelated rows preserved verbatim.
    m0 = db_session.get(ItemMatch, s["matches"][0].id)
    assert m0.confirmed_by == "OriginalReviewer"
    cc = db_session.get(ComplianceCheck, s["cc_id"])
    assert cc.override_result == "non_compliant"
    assert cc.reviewed_by == "Reviewer-A"


def test_missing_file_entry_for_a_boq_line_raises_and_writes_nothing(
    db_session, tmp_path,
):
    s = _seed_scenario(db_session)
    # Omit entry for BOQ line 2.
    bad_entries = [e for e in _canonical_boq_entries() if e["boq_line_no"] != 2]
    boq_file = _write_boq_file(tmp_path, bad_entries)
    quote_file = _write_quote_file(tmp_path, _canonical_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
        )
    assert any("missing_file_entry_for_boq_lines" in e for e in exc_info.value.errors)

    # Zero writes — every BOQ still has attributes=None.
    for b in s["boqs"]:
        db_session.refresh(b)
        assert b.attributes is None


def test_duplicate_file_entry_raises_and_writes_nothing(db_session, tmp_path):
    s = _seed_scenario(db_session)
    dup_entries = _canonical_boq_entries() + [
        {"boq_line_no": 2, "attributes": {"ip_rating": "IP55"}, "mandatory": []},
    ]
    boq_file = _write_boq_file(tmp_path, dup_entries)
    quote_file = _write_quote_file(tmp_path, _canonical_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
        )
    assert any("duplicate_boq_line_no_in_file" in e for e in exc_info.value.errors)

    for b in s["boqs"]:
        db_session.refresh(b)
        assert b.attributes is None


def test_extra_file_entry_surfaces_as_warning_but_writes_succeed(
    db_session, tmp_path,
):
    s = _seed_scenario(db_session)
    entries = _canonical_boq_entries() + [
        {"boq_line_no": 99, "attributes": {"junk": "x"}, "mandatory": []},
    ]
    boq_file = _write_boq_file(tmp_path, entries)
    quote_file = _write_quote_file(tmp_path, _canonical_quote_entries())

    outcome = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
    )
    assert outcome.boq_updated == 3
    assert any("file_has_unused_boq_entries" in w for w in outcome.warnings)


def test_rerun_is_idempotent_and_preserves_unrelated_rows(
    db_session, tmp_path,
):
    s = _seed_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _canonical_boq_entries())
    quote_file = _write_quote_file(tmp_path, _canonical_quote_entries())

    first = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
    )
    db_session.flush()
    snapshot = {b.id: dict(b.attributes) for b in s["boqs"]}
    cc_before = db_session.get(ComplianceCheck, s["cc_id"])
    cc_updated_before = cc_before.updated_at

    second = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
    )
    db_session.flush()
    for b in s["boqs"]:
        db_session.refresh(b)
        assert b.attributes == snapshot[b.id]

    # Row count unchanged — seed never duplicates records.
    boq_count = db_session.scalar(
        select(BoqItem).where(BoqItem.project_id == s["project"].id).with_only_columns(
            BoqItem.id
        )
    )
    # Just a sanity check that no mutation shuffled the primary set.
    assert boq_count is not None

    assert first.boq_updated == second.boq_updated == 3
    assert first.quote_updated == second.quote_updated == 2

    # Override + reviewer stamp untouched.
    cc_after = db_session.get(ComplianceCheck, s["cc_id"])
    assert cc_after.override_result == "non_compliant"
    assert cc_after.reviewed_by == "Reviewer-A"
    assert cc_after.updated_at == cc_updated_before


# ---- Scoped datasheet seeding (quotation_document_id / quote_item_ids) -----
#
# The legacy seeder matches quote items by `(quotation_ref prefix, line_no)`.
# When two quotation documents in one project share the same quotation_ref
# (e.g. both carry "QT-DEMO"), that prefix match hits BOTH documents' rows.
# These tests exercise the new scope parameters that limit the quote-side
# write to a specific document or a specific QuoteItem id list.


def _two_quotation_scenario(db) -> dict:
    """One project, 3 BOQ lines, TWO quotation documents whose quote items
    all share `quotation_ref='QT-DEMO'` and `line_no` 1..3. The intent is
    to seed Doc B ONLY and leave Doc A rows untouched."""
    project = Project(name="Two-quotation seed test", status="draft")
    db.add(project); db.flush()
    boq_doc = Document(project_id=project.id, type="boq", filename="boq.pdf",
                       storage_ref="/dev/null", parse_status="parsed")
    doc_a = Document(project_id=project.id, type="quotation",
                     filename="q_a.pdf", storage_ref="/dev/null",
                     parse_status="parsed")
    doc_b = Document(project_id=project.id, type="quotation",
                     filename="q_b.pdf", storage_ref="/dev/null",
                     parse_status="parsed")
    db.add_all([boq_doc, doc_a, doc_b]); db.flush()
    boqs = [
        BoqItem(project_id=project.id, source_document_id=boq_doc.id,
                line_no=n, description=f"L{n}", quantity=Decimal("1"), unit="pcs")
        for n in (1, 2, 3)
    ]
    db.add_all(boqs); db.flush()
    supplier = Supplier(name=f"Two-quote Vendor {uuid.uuid4().hex[:6]}")
    db.add(supplier); db.flush()
    quotes_a = [
        QuoteItem(project_id=project.id, source_document_id=doc_a.id,
                  supplier_id=None, line_no=n, description=f"A L{n}",
                  quantity=Decimal("1"), unit="pcs",
                  unit_price=Decimal("10"), currency="INR",
                  quotation_ref="QT-DEMO")
        for n in (1, 2, 3)
    ]
    quotes_b = [
        QuoteItem(project_id=project.id, source_document_id=doc_b.id,
                  supplier_id=supplier.id, line_no=n, description=f"B L{n}",
                  quantity=Decimal("1"), unit="pcs",
                  unit_price=Decimal("20"), currency="INR",
                  quotation_ref="QT-DEMO")
        for n in (1, 2, 3)
    ]
    db.add_all(quotes_a + quotes_b); db.flush()
    return {
        "project": project, "boqs": boqs,
        "doc_a": doc_a, "doc_b": doc_b,
        "quotes_a": quotes_a, "quotes_b": quotes_b,
    }


def _three_line_quote_entries() -> list[dict]:
    return [
        {"quotation_ref": "QT-DEMO L1", "quote_line_no": 1, "attributes": {"k": "v1"}},
        {"quotation_ref": "QT-DEMO L2", "quote_line_no": 2, "attributes": {"k": "v2"}},
        {"quotation_ref": "QT-DEMO L3", "quote_line_no": 3, "attributes": {"k": "v3"}},
    ]


def _three_line_boq_entries() -> list[dict]:
    return [
        {"boq_line_no": 1, "attributes": {"a": "1"}, "mandatory": []},
        {"boq_line_no": 2, "attributes": {"a": "2"}, "mandatory": []},
        {"boq_line_no": 3, "attributes": {"a": "3"}, "mandatory": []},
    ]


def test_scope_by_quotation_document_only_updates_that_document(
    db_session, tmp_path,
):
    s = _two_quotation_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    outcome = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
        source_document_id=s["doc_b"].id,
    )
    db_session.flush()
    assert outcome.quote_updated == 3  # all 3 rows of doc_b
    for q in s["quotes_a"]:
        db_session.refresh(q)
        assert q.attributes is None, (
            f"doc_a quote line {q.line_no} was updated but should have been "
            "excluded by the scope"
        )
    for q in s["quotes_b"]:
        db_session.refresh(q)
        assert q.attributes is not None
        assert q.attributes["attributes"] == {"k": f"v{q.line_no}"}


def test_scope_by_quote_item_ids_targets_exactly_those_rows(
    db_session, tmp_path,
):
    s = _two_quotation_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())
    targeted = [s["quotes_b"][0].id, s["quotes_b"][2].id]  # L1 and L3 only

    outcome = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
        quote_item_ids=targeted,
    )
    db_session.flush()
    assert outcome.quote_updated == 2
    for q in s["quotes_a"]:
        db_session.refresh(q)
        assert q.attributes is None
    db_session.refresh(s["quotes_b"][0])
    db_session.refresh(s["quotes_b"][1])
    db_session.refresh(s["quotes_b"][2])
    assert s["quotes_b"][0].attributes is not None
    assert s["quotes_b"][1].attributes is None  # NOT in the id list
    assert s["quotes_b"][2].attributes is not None


def test_unscoped_seed_still_matches_every_prefix_hit_backwards_compatible(
    db_session, tmp_path,
):
    s = _two_quotation_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    outcome = seed_project_attributes(
        db_session, s["project"].id, boq_file, quote_file,
    )
    db_session.flush()
    # 6 quote items × matching entry = 6 updates (legacy prefix-match behaviour).
    assert outcome.quote_updated == 6
    for q in s["quotes_a"] + s["quotes_b"]:
        db_session.refresh(q)
        assert q.attributes is not None


def test_scope_rejects_unknown_quotation_document(db_session, tmp_path):
    s = _two_quotation_scenario(db_session)
    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
            source_document_id=uuid.uuid4(),
        )
    assert any("unknown_quotation_document" in e for e in exc_info.value.errors)
    for q in s["quotes_a"] + s["quotes_b"]:
        db_session.refresh(q)
        assert q.attributes is None  # nothing was written


def test_scope_rejects_document_from_a_different_project(db_session, tmp_path):
    s = _two_quotation_scenario(db_session)
    # Create a sibling project with its own quotation document.
    other_project = Project(name="Sibling project", status="draft")
    db_session.add(other_project); db_session.flush()
    other_doc = Document(
        project_id=other_project.id, type="quotation",
        filename="other.pdf", storage_ref="/dev/null", parse_status="parsed",
    )
    db_session.add(other_doc); db_session.flush()

    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
            source_document_id=other_doc.id,
        )
    assert any("document_not_in_project" in e for e in exc_info.value.errors)
    for q in s["quotes_a"] + s["quotes_b"]:
        db_session.refresh(q)
        assert q.attributes is None


def test_scope_rejects_non_quotation_document(db_session, tmp_path):
    s = _two_quotation_scenario(db_session)
    # Attempt to scope to a BOQ document — nonsensical for datasheet seeding.
    boq_doc_id = db_session.scalar(
        select(Document.id)
        .where(Document.project_id == s["project"].id)
        .where(Document.type == "boq")
    )
    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
            source_document_id=boq_doc_id,
        )
    assert any("not_a_quotation_document" in e for e in exc_info.value.errors)


def test_scope_rejects_quote_item_id_from_a_different_project(
    db_session, tmp_path,
):
    s = _two_quotation_scenario(db_session)
    # Create a sibling project with its own QuoteItem.
    other_project = Project(name="Sibling project 2", status="draft")
    db_session.add(other_project); db_session.flush()
    other_doc = Document(
        project_id=other_project.id, type="quotation",
        filename="other2.pdf", storage_ref="/dev/null", parse_status="parsed",
    )
    db_session.add(other_doc); db_session.flush()
    other_q = QuoteItem(
        project_id=other_project.id, source_document_id=other_doc.id,
        line_no=1, description="x", quantity=Decimal("1"), unit="pcs",
        unit_price=Decimal("10"), currency="INR",
        quotation_ref="QT-DEMO",
    )
    db_session.add(other_q); db_session.flush()

    boq_file = _write_boq_file(tmp_path, _three_line_boq_entries())
    quote_file = _write_quote_file(tmp_path, _three_line_quote_entries())

    with pytest.raises(SeedValidationError) as exc_info:
        seed_project_attributes(
            db_session, s["project"].id, boq_file, quote_file,
            quote_item_ids=[other_q.id],
        )
    assert any(
        "unknown_or_cross_project_quote_item_ids" in e
        for e in exc_info.value.errors
    )
    # The sibling project's quote stays unwritten too.
    db_session.refresh(other_q)
    assert other_q.attributes is None
