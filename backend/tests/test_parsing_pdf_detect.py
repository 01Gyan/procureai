"""Unit tests for the PDF BOQ column auto-detection.

Regression for: a real buyer BOQ PDF whose left-hand column held a Department
name (e.g. ``Orthopedic``) landed inside the synthetic layout's ``code``
x-band (65-125), so the department leaked out as ``item_code`` while the
``qty`` cell on the right stayed empty. The parser now derives column
x-ranges from the PDF's own header row and falls back to the synthetic
layout only when no header row is found — existing synthetic coverage
(``test_parse_boq_pdf_produces_15_items_with_source_refs``) stays green.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest

from app.services.parsing import (
    _detect_boq_columns,
    _collect_spans,
    _parse_boq_qty_cell,
    parse_boq,
)


def _write_pdf(path: Path, page_cells: list[tuple[float, float, str]]) -> Path:
    """Render a single-page PDF whose text spans sit at exact (x, y) positions.

    Each cell is ``(x, y, text)``; the renderer uses PyMuPDF's ``insert_text``
    so the span's bbox matches the x we give it — that is what the parser
    reads via ``get_text("dict")``.
    """
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4
    for x, y, text in page_cells:
        page.insert_text((x, y), text, fontsize=10)
    doc.save(str(path))
    doc.close()
    return path


# ---- _detect_boq_columns: header detection on page 1 ----------------------


def test_detect_boq_columns_from_header_without_code(tmp_path):
    """A BOQ whose header is ``# Description QTY Unit`` (no CODE column) must
    produce a layout with no ``code`` key — the parser must not try to read a
    code column that does not exist."""
    pdf = _write_pdf(tmp_path / "no_code.pdf", [
        (130, 100, "Orthopedic"),           # department sidebar, NOT a header
        (40,  130, "#"),
        (160, 130, "Description"),
        (440, 130, "QTY"),
        (480, 130, "Unit"),
        (40,  160, "1"),
        (160, 160, "Bon drills set - Large"),
        (440, 160, "6"),
        (480, 160, "Set"),
    ])
    doc = pymupdf.open(str(pdf))
    spans = _collect_spans(doc)
    doc.close()
    cols = _detect_boq_columns(spans)

    assert cols is not None, "header row with # / Description / QTY / Unit must be detected"
    assert set(cols) == {"line", "desc", "qty", "unit"}
    assert "code" not in cols
    # Column order is left-to-right and non-overlapping.
    lo_line, hi_line = cols["line"]
    lo_desc, hi_desc = cols["desc"]
    lo_qty, hi_qty = cols["qty"]
    lo_unit, hi_unit = cols["unit"]
    assert lo_line == 0 and hi_line == lo_desc  # line extends left to 0
    assert hi_desc == lo_qty
    assert hi_qty == lo_unit
    assert hi_unit == float("inf")


def test_detect_boq_columns_from_header_with_code(tmp_path):
    """Header with ``# Code Description QTY Unit`` keeps the ``code`` column."""
    pdf = _write_pdf(tmp_path / "with_code.pdf", [
        (40,  100, "#"),
        (70,  100, "Code"),
        (130, 100, "Description"),
        (440, 100, "QTY"),
        (480, 100, "Unit"),
    ])
    doc = pymupdf.open(str(pdf))
    spans = _collect_spans(doc)
    doc.close()
    cols = _detect_boq_columns(spans)

    assert cols is not None
    assert set(cols) == {"line", "code", "desc", "qty", "unit"}


def test_detect_boq_columns_returns_none_without_header(tmp_path):
    """A PDF with only body cells and no header row falls back to the synthetic
    layout — detection must return None so the caller picks the default."""
    pdf = _write_pdf(tmp_path / "bodyonly.pdf", [
        (40, 100, "1"),
        (160, 100, "Some item"),
        (440, 100, "5"),
        (480, 100, "Nos"),
    ])
    doc = pymupdf.open(str(pdf))
    spans = _collect_spans(doc)
    doc.close()
    assert _detect_boq_columns(spans) is None


# ---- parse_boq end-to-end: Orthopedic sidebar + missing CODE column -------


def test_parse_boq_no_code_column_does_not_leak_department_as_item_code(tmp_path):
    """The real failure: ``Orthopedic`` in a left sidebar landed in the code
    x-band and became item_code, while qty was lost.

    With header-derived columns, ``item_code`` stays None (there IS no code
    column in the PDF) and quantity / unit come through correctly.
    """
    pdf = _write_pdf(tmp_path / "boq_no_code.pdf", [
        # Document header — NOT a BOQ header row.
        (40, 60, "Department: Orthopedic"),

        # Table header row.
        (40,  100, "#"),
        (160, 100, "Description"),
        (440, 100, "QTY"),
        (480, 100, "Unit"),

        # Row 1
        (40,  130, "1"),
        (160, 130, "Bon drills set - Large"),
        (440, 130, "6"),
        (480, 130, "Set"),

        # Row 2
        (40,  160, "2"),
        (160, 160, "Bon drills set - Small"),
        (440, 160, "6"),
        (480, 160, "Set"),

        # Row 3
        (40,  190, "3"),
        (160, 190, "Item description not stated in public"),
        (440, 190, "12"),
        (480, 190, "Not stated"),
    ])

    result = parse_boq(pdf)
    assert len(result.items) == 3

    descs = [i.description for i in result.items]
    assert descs == [
        "Bon drills set - Large",
        "Bon drills set - Small",
        "Item description not stated in public",
    ]
    # No item_code bleed: the PDF has no CODE column, so nothing — not
    # "Orthopedic", not the row description — ends up as item_code.
    assert all(i.item_code is None for i in result.items), (
        [i.item_code for i in result.items]
    )
    # Quantities are read correctly from the detected QTY column.
    assert [i.quantity for i in result.items] == [
        Decimal("6"), Decimal("6"), Decimal("12"),
    ]
    # Units come through verbatim; "Not stated" is a non-standard unit value
    # and is flagged per row but not discarded.
    assert [i.unit for i in result.items] == ["Set", "Set", "Not stated"]


# ---- Backward compatibility: synthetic BOQ still parses --------------------


DATASET_PDF = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source" / "pdf" / "boq.pdf"
)


@pytest.mark.skipif(not DATASET_PDF.exists(), reason="synthetic dataset not present")
def test_parse_boq_synthetic_still_detects_header_and_keeps_codes():
    """The synthetic BOQ's header row is ``# CODE DESCRIPTION / SPECIFICATION
    QTY UNIT``; auto-detection must match the long-standing hardcoded layout
    so the 15-row test keeps passing."""
    result = parse_boq(DATASET_PDF)
    assert len(result.items) == 15
    assert result.items[0].item_code == "BOQ-001"
    assert result.items[0].quantity == Decimal("8")
    assert result.items[0].unit == "nos"


# ---- _parse_boq_qty_cell: strict / rescue / missing ------------------------


@pytest.mark.parametrize("raw, expected", [
    ("6", Decimal("6")),
    ("6.5", Decimal("6.5")),
    ("1,234", Decimal("1234")),
    ("1,234.56", Decimal("1234.56")),
    ("  12 ", Decimal("12")),
])
def test_parse_boq_qty_cell_accepts_standard_number_formats(raw, expected):
    """Integers, decimals, and comma-separated thousands all parse cleanly
    with no warning."""
    qty, warn = _parse_boq_qty_cell(raw)
    assert qty == expected
    assert warn is None


def test_parse_boq_qty_cell_extracts_leading_number_before_amendment_text():
    """The real failure: a QTY cell that reads
    ``"6 Revised and final quantity stated as 6."`` must yield 6 with a
    ``quantity_cell_has_trailing_text`` warning — the amendment narrative
    is never substituted for a missing number, but the leading number in
    the QTY column itself is kept."""
    qty, warn = _parse_boq_qty_cell(
        "6 Revised and final quantity stated as 6."
    )
    assert qty == Decimal("6")
    assert warn == "quantity_cell_has_trailing_text"


def test_parse_boq_qty_cell_handles_12_with_trailing_text():
    qty, warn = _parse_boq_qty_cell("12 Revised quantity")
    assert qty == Decimal("12")
    assert warn == "quantity_cell_has_trailing_text"


def test_parse_boq_qty_cell_rejects_narrative_only_cell():
    """A QTY cell that holds ``"Quantity revised as per amendment."`` with
    NO leading number must return None + ``non_numeric_quantity:...`` —
    the narrative cannot stand in for a quantity."""
    qty, warn = _parse_boq_qty_cell("Quantity revised as per amendment.")
    assert qty is None
    assert warn == "non_numeric_quantity:Quantity revised as per amendment."


def test_parse_boq_qty_cell_rejects_empty_as_missing_quantity():
    qty, warn = _parse_boq_qty_cell("")
    assert qty is None
    assert warn == "missing_quantity"
    qty, warn = _parse_boq_qty_cell("   ")
    assert qty is None
    assert warn == "missing_quantity"


def test_parse_boq_qty_cell_does_not_match_leading_digit_in_token():
    """A fragment like ``"6mm pipe"`` (a description that leaked into the
    column) must NOT be read as quantity 6 — the leading number is only
    accepted when it is a standalone token."""
    qty, warn = _parse_boq_qty_cell("6mm pipe")
    assert qty is None
    assert warn and warn.startswith("non_numeric_quantity:")


# ---- End-to-end: amendment text in QTY column, three-row buyer BOQ --------


def test_parse_boq_amendment_text_in_qty_column_still_yields_6_6_12(tmp_path):
    """The user's reported failure: Excel showed 6/6/12, PDF showed missing
    quantities with warnings like
    ``non_numeric_quantity:6 Revised and final quantity stated as 6.``

    This simulates a PDF where the QTY column cell holds the amendment
    narrative in addition to the number. After the fix, each row's
    ``.quantity`` is the number, the amendment text is discarded with
    ``quantity_cell_has_trailing_text`` warning, and neither description
    nor department leaks into ``item_code``.
    """
    pdf = _write_pdf(tmp_path / "boq_amendment.pdf", [
        # Document header — not a BOQ header row.
        (40, 60, "Department: Orthopedic"),

        # Table header row.
        (40,  100, "#"),
        (160, 100, "Description"),
        (440, 100, "QTY"),
        (480, 100, "Unit"),

        # Row 1 — number + amendment text in the QTY cell.
        (40,  130, "1"),
        (160, 130, "Bon drills set - Large"),
        (440, 130, "6 Revised and final quantity stated as 6."),
        (480, 130, "Set"),

        # Row 2 — clean number in QTY.
        (40,  170, "2"),
        (160, 170, "Bon drills set - Small"),
        (440, 170, "6"),
        (480, 170, "Set"),

        # Row 3 — larger number + narrative.
        (40,  210, "3"),
        (160, 210, "Item description not stated in public"),
        (440, 210, "12 As per amendment"),
        (480, 210, "Not stated"),
    ])

    result = parse_boq(pdf)
    assert len(result.items) == 3

    assert [i.quantity for i in result.items] == [
        Decimal("6"), Decimal("6"), Decimal("12"),
    ]
    # No item_code bleed from the Department sidebar.
    assert all(i.item_code is None for i in result.items)
    # Row 1 and Row 3 carry the trailing-text warning; Row 2 is clean.
    assert "quantity_cell_has_trailing_text" in (result.items[0].warnings or [])
    assert "quantity_cell_has_trailing_text" not in (result.items[1].warnings or [])
    assert "quantity_cell_has_trailing_text" in (result.items[2].warnings or [])
    # No legacy non_numeric_quantity warning on these rows — the rescue
    # path took over.
    assert not any(
        w.startswith("non_numeric_quantity") for w in (result.items[0].warnings or [])
    )


def test_parse_boq_qty_cell_narrative_only_yields_none_with_missing_quantity(tmp_path):
    """A row whose QTY cell is purely narrative must persist with
    ``quantity = None`` and the appropriate warning — never a fabricated
    value from the description or the amendment text."""
    pdf = _write_pdf(tmp_path / "boq_no_qty.pdf", [
        (40,  100, "#"),
        (160, 100, "Description"),
        (440, 100, "QTY"),
        (480, 100, "Unit"),

        (40,  130, "1"),
        (160, 130, "Hemodialysis consumables kit"),
        (440, 130, "To be finalised at award"),
        (480, 130, "Nos"),
    ])

    result = parse_boq(pdf)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.quantity is None
    assert item.description == "Hemodialysis consumables kit"
    # Warning names what the cell actually held so a reviewer sees it.
    assert any(
        w.startswith("non_numeric_quantity:To be finalised at award")
        for w in (item.warnings or [])
    )
