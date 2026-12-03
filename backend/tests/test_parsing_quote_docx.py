"""Supplier quotation parsing — DOCX happy path + non-invention guards."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from docx import Document

from app.services.parsing import ParseError
from app.services.parsing_quote_docx import parse_quote_docx


def _build_quote_docx(
    path: Path,
    rows: list[list[str]],
    preamble: list[str] | None = None,
) -> Path:
    doc = Document()
    for line in (preamble or []):
        doc.add_paragraph(line)
    if rows:
        table = doc.add_table(rows=len(rows), cols=len(rows[0]))
        for r_idx, row in enumerate(rows):
            for c_idx, value in enumerate(row):
                table.cell(r_idx, c_idx).text = value
    doc.save(str(path))
    return path


def test_parse_quote_docx_happy_path(tmp_path: Path):
    path = _build_quote_docx(
        tmp_path / "quote.docx",
        rows=[
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
            ["1", "Cable 2.5 sqmm Cu", "100", "m", "50"],
            ["2", "MCB 32A DP", "20", "nos", "350"],
        ],
        preamble=[
            "Supplier: Demo Electrical",
            "Quotation Ref: QT-1",
            "Currency: INR",
            "Tax: 18%",
        ],
    )
    result = parse_quote_docx(path, original_filename="quote.docx")
    assert result.supplier_name_raw == "Demo Electrical"
    assert result.quotation_ref == "QT-1"
    assert result.tax_pct == Decimal("18")
    assert len(result.items) == 2
    assert result.items[0].unit_price == Decimal("50")


def test_parse_quote_docx_never_zeros_missing_tax(tmp_path: Path):
    path = _build_quote_docx(
        tmp_path / "no_tax.docx",
        rows=[
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
            ["1", "Widget", "10", "nos", "100"],
        ],
    )
    result = parse_quote_docx(path, original_filename="no_tax.docx")
    assert result.tax_pct is None
    assert "missing_tax_rate" in result.doc_warnings


def test_parse_quote_docx_rejects_legacy_doc(tmp_path: Path):
    path = tmp_path / "quote.doc"
    path.write_bytes(b"not a docx")
    with pytest.raises(ParseError, match="legacy_doc_not_supported"):
        parse_quote_docx(path, original_filename="quote.doc")


def test_parse_quote_docx_with_no_recognisable_table(tmp_path: Path):
    path = _build_quote_docx(
        tmp_path / "bare.docx",
        rows=[["foo", "bar"], ["baz", "qux"]],
    )
    result = parse_quote_docx(path, original_filename="bare.docx")
    assert result.items == []
    assert any("unsupported_quote_layout" in w for w in result.doc_warnings)
