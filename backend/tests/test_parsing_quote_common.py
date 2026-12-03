"""Shared quotation-parser helpers — unit tests."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.parsing_quote_common import (
    find_header_row,
    match_quote_header,
    scan_metadata,
    try_lead_weeks,
    try_number,
    try_percent,
    try_warr_months,
)


@pytest.mark.parametrize("label,canonical", [
    ("Sl. No.",         "line"),
    ("Item Description","desc"),
    ("Quantity",        "qty"),
    ("UOM",             "unit"),
    ("Unit Price",      "unit_price"),
    ("Quoted Rate",     "unit_price"),
    ("Basic Rate",      "unit_price"),
    ("Discount %",      "discount_pct"),
    ("GST %",           "tax_pct"),
    ("Freight Charges", "freight"),
    ("Lead (weeks)",    "lead"),
    ("Warranty (months)","warranty"),
    ("Line Total",      "line_total"),
    ("Exclusions",      "exclusions"),
    ("",                None),
    ("Rubbish",         None),
])
def test_quote_header_matches_common_variations(label, canonical):
    assert match_quote_header(label) == canonical


def test_try_number_strips_currency_prefix_and_thousands_commas():
    assert try_number("1,234.50") == Decimal("1234.50")
    assert try_number("INR 10,900.00") == Decimal("10900.00")
    assert try_number("Rs. 100") == Decimal("100")
    assert try_number("₹ 42") == Decimal("42")
    assert try_number("") is None
    assert try_number(None) is None
    assert try_number("abc") is None


def test_try_percent_returns_none_for_missing_never_zero():
    # Non-invention rule: a blank tax cell is NOT 0%.
    assert try_percent("") is None
    assert try_percent(None) is None
    assert try_percent("not a number") is None
    assert try_percent("18%") == Decimal("18")
    assert try_percent("18 %") == Decimal("18")
    assert try_percent("18") == Decimal("18")


def test_try_lead_and_warranty_handle_w_m_suffixes_and_bare_numbers():
    assert try_lead_weeks("8w") == 8
    assert try_lead_weeks("8") == 8
    assert try_lead_weeks("8 weeks") == 8
    assert try_lead_weeks("") is None
    assert try_warr_months("36m") == 36
    assert try_warr_months("36") == 36
    assert try_warr_months("") is None


def test_scan_metadata_extracts_marker_next_cell_shape():
    rows = [
        ["Supplier Name:", "Demo Electrical Supplies"],
        ["Quotation Ref:", "QT-2026-01"],
        ["Currency:", "INR"],
        ["Tax:", "18%"],
    ]
    meta = scan_metadata(rows)
    assert meta["supplier"] == "Demo Electrical Supplies"
    assert meta["quotation_ref"] == "QT-2026-01"
    assert meta["currency"] == "INR"
    assert meta["tax_pct"] == "18"  # normalised through try_percent


def test_scan_metadata_extracts_marker_same_cell_shape():
    rows = [
        ["Supplier: Demo Electrical Supplies"],
        ["Quotation Ref: QT-2026-01"],
    ]
    meta = scan_metadata(rows)
    assert meta["supplier"] == "Demo Electrical Supplies"
    assert meta["quotation_ref"] == "QT-2026-01"


def test_find_header_row_needs_three_recognised_quote_headers():
    rows = [
        ["Quotation for Acme"],
        ["Sl.", "Item Description", "Qty", "Unit", "Unit Price"],
        ["1", "Cable 2.5 sqmm", "100", "m", "50"],
    ]
    idx, headers = find_header_row(rows)
    assert idx == 1
    assert headers["desc"] == 1
    assert headers["qty"] == 2
    assert headers["unit"] == 3
    assert headers["unit_price"] == 4


def test_find_header_row_returns_none_when_no_quote_headers():
    rows = [["foo", "bar"], ["baz", "qux"]]
    idx, headers = find_header_row(rows)
    assert idx is None
    assert headers == {}
