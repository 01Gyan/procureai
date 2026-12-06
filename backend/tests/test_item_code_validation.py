"""Unit tests for PDF item_code validation and the persistence-boundary
field-length guard in `_persist_boq_items`.

These are the regressions for the Hemodialysis / `varchar(100)` overflow:
unrelated paragraph text + a government URL landed in the `code` x-band of
the PDF row and became `item_code`, which overflowed the DB column at commit.
The validator rejects URLs and sentence-like fragments; the persistence
boundary nulls over-length values as a last-resort guard and the endpoint
translates any surviving DataError into a 422 (not a 500 with raw SQL).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy import exc as sa_exc

from app.api.documents import _persist_boq_items, _sanitize_boq_field
from app.services.parsing import ParseBoqResult, ParsedBoqItem, _validate_item_code


# ---- _validate_item_code: accepts real codes, rejects paragraph/URL -------


@pytest.mark.parametrize("code", [
    "BOQ-001",
    "C-9",
    "MCB 63A",          # legitimate code with a space
    "Cable 2.5mm",       # legitimate code with a space + a dot
    "4C-1.5SQMM",        # hyphenated token with a dot
    "A/1",               # slash-separated
])
def test_validate_item_code_preserves_real_codes(code):
    validated, warn = _validate_item_code(code)
    assert validated == code
    assert warn is None


def test_validate_item_code_rejects_url():
    s = "Hemodialysis https://www.mohfw.gov.in/notice"
    validated, warn = _validate_item_code(s)
    assert validated is None
    assert warn == "item_code_looks_like_url"


def test_validate_item_code_rejects_http_url_only():
    validated, warn = _validate_item_code("http://example.com/x")
    assert validated is None
    assert warn == "item_code_looks_like_url"


def test_validate_item_code_rejects_sentence_fragment():
    # Paragraph text that landed in the code x-band — ends with a period and
    # a space, so it reads as prose, not a code.
    s = "Please refer to the attached specifications. See annexure A."
    validated, warn = _validate_item_code(s)
    assert validated is None
    assert warn == "item_code_looks_like_sentence"


def test_validate_item_code_rejects_newline_wrapped_text():
    validated, warn = _validate_item_code("line one\nline two")
    assert validated is None
    assert warn == "item_code_contains_newline"


def test_validate_item_code_discards_overlong_value_without_truncation():
    # 101 characters: exceeds the DB column by exactly one. The validator
    # discards the value rather than truncating it — truncation would create
    # a real-looking code from paragraph text.
    s = "A" * 101
    validated, warn = _validate_item_code(s)
    assert validated is None
    assert warn is not None
    assert warn.startswith("item_code_discarded_too_long:")


def test_validate_item_code_accepts_exactly_100_chars():
    s = "A" * 100
    validated, warn = _validate_item_code(s)
    assert validated == s
    assert warn is None


def test_validate_item_code_handles_blank_and_none():
    assert _validate_item_code("") == (None, None)
    assert _validate_item_code("   ") == (None, None)


# ---- _sanitize_boq_field: persistence-boundary length guard ---------------


def test_sanitize_boq_field_returns_value_when_within_limit():
    warnings: list[str] = []
    assert _sanitize_boq_field("ABC-123", 100, "item_code_discarded_too_long", warnings) == "ABC-123"
    assert warnings == []


def test_sanitize_boq_field_nulls_value_when_too_long():
    warnings: list[str] = []
    too_long = "A" * 120
    result = _sanitize_boq_field(too_long, 100, "item_code_discarded_too_long", warnings)
    assert result is None
    assert warnings == ["item_code_discarded_too_long:120"]


def test_sanitize_boq_field_passes_none_through():
    warnings: list[str] = []
    assert _sanitize_boq_field(None, 100, "unit_discarded_too_long", warnings) is None
    assert warnings == []


# ---- _persist_boq_items: survives a too-long item_code + unit -------------


def _make_item(**overrides):
    base = dict(
        line_no=1,
        item_code="BOQ-001",
        description="MCB 63A — 4-pole",
        specification=None,
        quantity=Decimal("10"),
        unit="Nos",
        source_ref={"page_no": 1, "line_no": 1, "raw_text": "original"},
        warnings=[],
    )
    base.update(overrides)
    return ParsedBoqItem(**base)


class _StubDoc:
    id = uuid.uuid4()
    project_id = uuid.uuid4()


def test_persist_boq_items_sanitizes_overlong_item_code_before_insert():
    """A legitimate BOQ row with a too-long item_code must still persist;
    the item_code is nulled and the row carries a warning."""
    db = MagicMock()
    added: list = []
    db.add.side_effect = lambda x: added.append(x)
    doc = _StubDoc()
    result = ParseBoqResult(items=[_make_item(item_code="X" * 150)], doc_warnings=[])

    count = _persist_boq_items(db, doc, result)

    assert count == 1
    assert len(added) == 1
    inserted = added[0]
    assert inserted.item_code is None
    assert inserted.description == "MCB 63A — 4-pole"
    assert inserted.quantity == Decimal("10")
    assert inserted.unit == "Nos"
    assert "item_code_discarded_too_long:150" in inserted.warnings
    # source_ref is preserved verbatim — the raw evidence of what was parsed
    # survives, so reviewers can see what came in.
    assert inserted.source_ref == {"page_no": 1, "line_no": 1, "raw_text": "original"}
    db.commit.assert_called_once()


def test_persist_boq_items_sanitizes_overlong_unit():
    db = MagicMock()
    added: list = []
    db.add.side_effect = lambda x: added.append(x)
    doc = _StubDoc()
    result = ParseBoqResult(items=[_make_item(unit="U" * 50)], doc_warnings=[])

    _persist_boq_items(db, doc, result)

    inserted = added[0]
    assert inserted.unit is None
    assert any(w.startswith("unit_discarded_too_long:50") for w in inserted.warnings)


def test_persist_boq_items_rolls_back_on_data_error():
    """If some other column still overflows at commit (schema drift), the
    whole transaction rolls back — no partial rows survive for the document."""
    db = MagicMock()
    db.commit.side_effect = sa_exc.DataError("INSERT ...", {}, Exception("boom"))
    doc = _StubDoc()
    result = ParseBoqResult(items=[_make_item()], doc_warnings=[])

    with pytest.raises(sa_exc.DataError):
        _persist_boq_items(db, doc, result)

    db.rollback.assert_called_once()


def test_persist_boq_items_only_deletes_rows_for_this_document():
    """Re-parsing document A must not touch document B's rows.

    ``_persist_boq_items`` scopes the pre-insert DELETE to the target
    document's ``source_document_id`` — the SQL predicate is inspected here
    so a future refactor that broadens the scope (e.g. by project) breaks
    this test loudly instead of silently wiping another document's items.
    """
    db = MagicMock()
    doc = _StubDoc()
    result = ParseBoqResult(items=[_make_item()], doc_warnings=[])

    _persist_boq_items(db, doc, result)

    # First DB call is the scoped DELETE; its statement must name
    # source_document_id in the WHERE clause.
    assert db.execute.call_count >= 1
    delete_stmt = db.execute.call_args_list[0].args[0]
    compiled = str(delete_stmt.compile(compile_kwargs={"literal_binds": False}))
    assert "boq_item" in compiled.lower()
    assert "source_document_id" in compiled.lower()
    # Guard: must not be an unscoped wipe-the-table DELETE.
    assert "where" in compiled.lower()
