"""Supplier quotation parsing — XLSX happy path + non-invention guards."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from app.services.parsing import ParseError
from app.services.parsing_quote_excel import parse_quote_excel


def _write_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    wb.save(str(path))
    return path


def test_parse_quote_xlsx_happy_path_with_doc_metadata(tmp_path: Path):
    path = _write_xlsx(tmp_path / "quote.xlsx", {
        "Quotation": [
            ["Supplier Name:", "Demo Electrical Supplies"],
            ["Quotation Ref:", "QT-DEMO-001"],
            ["Currency:", "INR"],
            ["Tax:", "18%"],
            [],
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price", "Lead",
             "Warranty"],
            [1, "Cable 2.5 sqmm Cu", 100, "m", 50, "8w", "36m"],
            [2, "MCB 32A DP", 20, "nos", 350, "6w", "24m"],
        ],
    })

    result = parse_quote_excel(path, original_filename="quote.xlsx")

    assert result.quotation_ref == "QT-DEMO-001"
    assert result.supplier_name_raw == "Demo Electrical Supplies"
    assert result.currency == "INR"
    assert result.tax_pct == Decimal("18")
    assert len(result.items) == 2
    first = result.items[0]
    assert first.description == "Cable 2.5 sqmm Cu"
    assert first.quantity == Decimal("100")
    assert first.unit == "m"
    assert first.unit_price == Decimal("50")
    assert first.lead_time_weeks == 8
    assert first.warranty_months == 36
    # line_total is computed only when quantity is present
    assert first.line_total == Decimal("5000.0000")
    # source_ref preserves evidence
    assert first.source_ref["sheet"] == "Quotation"
    assert first.source_ref["filename"] == "quote.xlsx"
    assert "desc" in first.source_ref["cells"]
    assert "unit_price" in first.source_ref["cells"]


def test_parse_quote_xlsx_never_invents_tax_when_missing(tmp_path: Path):
    path = _write_xlsx(tmp_path / "no_tax.xlsx", {
        "Quote": [
            ["Supplier:", "Acme"],
            ["Ref:", "Q1"],
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
            [1, "Widget", 10, "nos", 100],
        ],
    })
    result = parse_quote_excel(path, original_filename="no_tax.xlsx")
    assert result.tax_pct is None
    assert "missing_tax_rate" in result.doc_warnings


def test_parse_quote_xlsx_rejects_wrong_extension(tmp_path: Path):
    path = tmp_path / "quote.pdf"
    path.write_bytes(b"%PDF-1.4")
    with pytest.raises(ParseError, match="unsupported_excel_extension"):
        parse_quote_excel(path, original_filename="quote.pdf")


def test_parse_quote_xlsx_reports_missing_supplier_and_ref(tmp_path: Path):
    path = _write_xlsx(tmp_path / "bare.xlsx", {
        "Quote": [
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
            [1, "Widget", 10, "nos", 100],
        ],
    })
    result = parse_quote_excel(path, original_filename="bare.xlsx")
    assert result.supplier_name_raw is None
    assert result.quotation_ref is None
    assert "missing_supplier_name" in result.doc_warnings
    assert "missing_quotation_ref" in result.doc_warnings
    assert len(result.items) == 1  # still extracts priced rows


def test_parse_quote_xlsx_skips_rows_without_price(tmp_path: Path):
    path = _write_xlsx(tmp_path / "partial.xlsx", {
        "Quote": [
            ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
            [1, "Priced item", 10, "nos", 100],
            [2, "Unpriced category heading", "", "", ""],
            [3, "Another priced item", 5, "nos", 200],
        ],
    })
    result = parse_quote_excel(path, original_filename="partial.xlsx")
    assert [it.description for it in result.items] == [
        "Priced item", "Another priced item",
    ]
