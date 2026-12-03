"""Supplier quotation parsing — CSV happy path + non-invention guards."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from app.services.parsing import ParseError
from app.services.parsing_quote_csv import parse_quote_csv


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    import csv
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerows(rows)
    return path


def test_parse_quote_csv_happy_path(tmp_path: Path):
    path = _write_csv(tmp_path / "quote.csv", [
        ["Supplier:", "Demo Electrical"],
        ["Quotation Ref:", "QT-1"],
        ["Currency:", "INR"],
        ["Tax:", "18%"],
        [],
        ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
        ["1", "Cable 2.5 sqmm Cu", "100", "m", "50"],
        ["2", "MCB 32A DP", "20", "nos", "350"],
    ])
    result = parse_quote_csv(path, original_filename="quote.csv")
    assert result.supplier_name_raw == "Demo Electrical"
    assert result.quotation_ref == "QT-1"
    assert result.tax_pct == Decimal("18")
    assert len(result.items) == 2
    assert result.items[0].unit_price == Decimal("50")
    assert result.items[0].line_total == Decimal("5000.0000")


def test_parse_quote_csv_never_zeros_missing_tax(tmp_path: Path):
    path = _write_csv(tmp_path / "no_tax.csv", [
        ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
        ["1", "Widget", "10", "nos", "100"],
    ])
    result = parse_quote_csv(path, original_filename="no_tax.csv")
    assert result.tax_pct is None
    assert "missing_tax_rate" in result.doc_warnings


def test_parse_quote_csv_rejects_wrong_extension(tmp_path: Path):
    path = tmp_path / "quote.pdf"
    path.write_bytes(b"not a csv")
    with pytest.raises(ParseError, match="unsupported_csv_extension"):
        parse_quote_csv(path, original_filename="quote.pdf")
