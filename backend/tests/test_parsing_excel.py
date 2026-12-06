"""Excel BOQ extraction — unit + integration tests.

All synthetic workbooks are built in memory with openpyxl. One optional
regression test runs against the IIT BHU Golden Demo workbook if it's present
at ``backend/storage/9fc77d9bab0041c8b58746da8e06b754.xls`` (skip otherwise
— the real file is gitignored for licensing reasons).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from app.services.parsing_excel import (
    _match_header_label,
    _norm_header,
    extract_excel_metadata,
    parse_boq_excel,
)


# ---- Helpers ---------------------------------------------------------------


def _write_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    wb = openpyxl.Workbook()
    # remove default sheet
    default = wb.active
    wb.remove(default)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    wb.save(str(path))
    return path


_GOLDEN_XLS = Path(__file__).resolve().parent.parent / "storage" / "9fc77d9bab0041c8b58746da8e06b754.xls"


# ---- Header matcher --------------------------------------------------------


def test_norm_header_strips_whitespace_newlines_and_trailing_punct():
    assert _norm_header("Estimated Rate \nin \nRs.     P.") == "estimated rate in rs. p"
    assert _norm_header("  TOTAL AMOUNT \n With Taxes  ") == "total amount with taxes"
    assert _norm_header("") == ""


@pytest.mark.parametrize("label,canonical", [
    ("Sl. No.",                          "sl"),
    ("S.No",                             "sl"),
    ("Item Description",                 "desc"),
    ("Quantity",                         "qty"),
    ("Units",                            "unit"),
    ("Estimated Rate in Rs. P.",         "estimated_rate"),
    ("BASIC RATE In Figures To be entered by the Bidder Rs. P", "basic_rate"),
    ("TOTAL AMOUNT With Taxes in Rs. P.","total_amount"),
    ("Something Unrelated",              None),
    ("",                                 None),
])
def test_match_header_label_accepts_common_variations(label, canonical):
    assert _match_header_label(label) == canonical


# ---- Happy path: xlsx with priced + parent + spacer rows -------------------


def _build_representative_boq(tmp_path: Path) -> Path:
    # Mimics the Golden Demo layout: metadata rows, header row, column-ordinal
    # row, then a mix of parent (unpriced) and child (priced) rows.
    rows = [
        ["Percentage BoQ"],                                     # row 1 — metadata
        ["Name of Work: Sample"],                               # row 2
        [],                                                     # row 3 — spacer
        ["Sl. No.", "Item Description", "Quantity",
         "Units", "Estimated Rate", "Total Amount"],            # row 4 — HEADER
        [1, 2, 3, 4, 5, 6],                                     # row 5 — column ordinals (must skip)
        [1, "Wiring parent", "", "", "", ""],                   # row 6 — parent (skip)
        [1, "Light point A", 10, "Nos", 100.0, 1000.0],         # row 7 — priced
        [1, "Light point B", 20, "Nos", 150.0, 3000.0],         # row 8 — priced
        [2, "Cable parent", "", "", "", ""],                    # row 9 — parent (skip)
        [2, "Cable 2.5mm", 500, "Mtr", 20.0, 10000.0],          # row 10 — priced
        ["", "", "", "", "", ""],                               # row 11 — blank (skip)
        [3, "Junction box", 5, "Nos", 450.5, 2252.5],           # row 12 — priced
    ]
    path = tmp_path / "boq.xlsx"
    return _write_xlsx(path, {"BoQ1": rows})


def test_parse_boq_xlsx_extracts_priced_rows_only(tmp_path):
    path = _build_representative_boq(tmp_path)
    result = parse_boq_excel(path, original_filename="boq.xlsx")

    assert [i.description for i in result.items] == [
        "Light point A", "Light point B", "Cable 2.5mm", "Junction box",
    ]
    assert [i.quantity for i in result.items] == [
        Decimal("10"), Decimal("20"), Decimal("500"), Decimal("5"),
    ]
    assert [i.unit for i in result.items] == ["Nos", "Nos", "Mtr", "Nos"]
    # openpyxl preserves int cells as int (→ "100"), float cells as float
    # (→ "450.5"); xlrd always returns floats. Both are accepted — the string
    # reflects the exact value as stored.
    assert [i.source_ref["estimated_rate"] for i in result.items] == [
        "100", "150", "20", "450.5",
    ]
    # Parent rows + column-ordinal row were skipped — honest doc warning.
    assert any(w.startswith("skipped_parent_rows:") for w in result.doc_warnings)


def test_parse_boq_xlsx_source_ref_carries_sheet_row_and_cells(tmp_path):
    path = _build_representative_boq(tmp_path)
    r = parse_boq_excel(path, original_filename="boq.xlsx")
    first = r.items[0]
    assert first.source_ref["filename"] == "boq.xlsx"
    assert first.source_ref["sheet"] == "BoQ1"
    assert first.source_ref["excel_row"] == 7
    # cells point at real Excel-letter positions, not synthetic ones.
    assert first.source_ref["cells"]["description"] == "B7"
    assert first.source_ref["cells"]["quantity"] == "C7"
    assert first.source_ref["cells"]["estimated_rate"] == "E7"
    assert first.source_ref["cells"]["total_amount"] == "F7"


def test_parse_boq_xlsx_sl_no_1_appears_three_times(tmp_path):
    """Numeric Sl.No. may repeat across parent + children — line_no is a
    sequential 1..N counter of priced rows, not the Sl.No. value."""
    path = _build_representative_boq(tmp_path)
    r = parse_boq_excel(path, original_filename="boq.xlsx")
    assert [i.line_no for i in r.items] == [1, 2, 3, 4]


# ---- Malformed / edge cases ------------------------------------------------


def test_parse_boq_xlsx_unknown_extension_raises(tmp_path):
    path = tmp_path / "foo.csv"
    path.write_text("a,b,c")
    from app.services.parsing import ParseError
    with pytest.raises(ParseError, match="unsupported_excel_extension"):
        parse_boq_excel(path)


def test_parse_boq_xlsx_missing_required_headers_returns_empty_with_warning(tmp_path):
    # A truly required header (Units) is missing — the sheet still cannot be
    # interpreted as a BOQ. `Estimated Rate` is NOT in this list (buyer BOQs
    # legitimately omit it); the test covers one of the remaining required
    # columns instead.
    rows = [
        ["Sl. No.", "Item Description", "Quantity"],  # no Units
        [1, "Something", 10],
    ]
    path = _write_xlsx(tmp_path / "noheader.xlsx", {"BoQ1": rows})
    r = parse_boq_excel(path, original_filename="noheader.xlsx")
    assert r.items == []
    assert any("missing_header_columns" in w and "unit" in w for w in r.doc_warnings)


# ---- Buyer BOQ (no Estimated Rate column) ---------------------------------


def test_pick_boq_sheet_matches_buyer_boq_name(tmp_path):
    """Sheets whose name CONTAINS 'boq' (e.g. 'Buyer_BOQ', 'Final BOQ') are
    picked as the BOQ sheet, not just names starting with 'boq'."""
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units"],
        [1, "Surgical masks N95", 2000, "Nos"],
        [2, "Medical gloves", 500, "Boxes"],
        [3, "Pulse oximeter",  50,   "Nos"],
    ]
    path = _write_xlsx(tmp_path / "buyer.xlsx", {"Buyer_BOQ": rows, "Notes": [["anything"]]})
    r = parse_boq_excel(path, original_filename="buyer.xlsx")
    assert [i.description for i in r.items] == [
        "Surgical masks N95", "Medical gloves", "Pulse oximeter",
    ]


def test_parse_boq_xlsx_buyer_boq_without_estimated_rate_emits_items_with_warning(tmp_path):
    """Buyer BOQs have no 'Estimated Rate' column. All three valid data rows
    are emitted; each row carries a `missing_estimated_rate` warning; the
    source_ref's estimated_rate field is null."""
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units"],
        [1, "Surgical masks N95", 2000, "Nos"],
        [2, "Medical gloves", 500, "Boxes"],
        [3, "Pulse oximeter",  50,   "Nos"],
    ]
    path = _write_xlsx(tmp_path / "buyer.xlsx", {"Buyer_BOQ": rows})
    r = parse_boq_excel(path, original_filename="buyer.xlsx")
    assert len(r.items) == 3
    for item in r.items:
        assert "missing_estimated_rate" in (item.warnings or [])
        assert item.source_ref["estimated_rate"] is None
    # Row-identity gates still work: description and quantity survive.
    assert [i.quantity for i in r.items] == [Decimal("2000"), Decimal("500"), Decimal("50")]
    assert [i.unit for i in r.items] == ["Nos", "Boxes", "Nos"]


def test_parse_boq_xlsx_buyer_boq_with_underscore_headers(tmp_path):
    """Regression: the live `Buyer_BOQ` workbook uses underscore-separated
    headers (Item_No, Item_Description, Required_Quantity, Unit) plus a
    cloud of unrelated columns (Tender_ID, Department, Source_URL, …).
    All three data rows must parse; none of the unrelated columns may be
    treated as sl / desc / qty / unit / code. Expected qty: 6, 6, 12."""
    headers = [
        "Tender_ID", "Tender_Reference", "Buyer_Organization", "Department",
        "Item_No", "Item_Description", "Technical_Specification",
        "Unit", "Required_Quantity", "Delivery_Location",
        "Source_Amendment", "Source_URL", "Data_Status", "Notes",
    ]
    rows = [
        headers,
        ["T-1", "REF-1", "AIIMS Delhi", "Nephrology",
         1, "Hemodialysis consumables kit", "Sterile · single-use",
         "Nos", 6, "Block A",
         "Amendment 1", "https://example.gov.in/notice1", "verified", ""],
        ["T-1", "REF-1", "AIIMS Delhi", "Nephrology",
         2, "Dialysis tubing set",         "ISO class, biocompatible",
         "Nos", 6, "Block A",
         "Amendment 1", "https://example.gov.in/notice2", "verified", ""],
        ["T-1", "REF-1", "AIIMS Delhi", "Nephrology",
         3, "Dialyser filters (high-flux)", "Capillary, polysulfone",
         "Nos", 12, "Block A",
         "Amendment 1", "https://example.gov.in/notice3", "verified", ""],
    ]
    path = _write_xlsx(tmp_path / "live.xlsx", {"Buyer_BOQ": rows})
    r = parse_boq_excel(path, original_filename="live.xlsx")

    expected_descs = [
        "Hemodialysis consumables kit",
        "Dialysis tubing set",
        "Dialyser filters (high-flux)",
    ]
    assert [i.description for i in r.items] == expected_descs
    assert [i.quantity for i in r.items] == [Decimal("6"), Decimal("6"), Decimal("12")]
    assert [i.unit for i in r.items] == ["Nos", "Nos", "Nos"]
    # None of Department / Tender_ID / Source_URL is permitted to become an
    # item code — the alias table has no entry that would match them, and
    # the Buyer_BOQ workbook has no Item Code column.
    assert all(i.item_code is None for i in r.items)
    # Buyer BOQ: no Estimated Rate column, so every row carries the warning
    # and source_ref.estimated_rate is null.
    for i in r.items:
        assert "missing_estimated_rate" in (i.warnings or [])
        assert i.source_ref["estimated_rate"] is None


def test_norm_header_treats_underscore_as_whitespace():
    """Underscore-separated headers must normalise to the same tokens as
    space-separated labels, otherwise live exports that use `Item_No` /
    `Required_Quantity` fail header detection."""
    assert _norm_header("Item_No") == "item no"
    assert _norm_header("Item_Description") == "item description"
    assert _norm_header("Required_Quantity") == "required quantity"
    assert _norm_header("Unit") == "unit"


def test_parse_boq_xlsx_accepts_numeric_string_sl_no(tmp_path):
    """Workbooks that text-format the Sl.No. column (so cells read '1', '2',
    '3') must still parse. Letters-only strings must still be rejected."""
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units"],
        ["1", "Masks",   100, "Nos"],
        ["2", "Gloves",  200, "Boxes"],
        ["3", "Monitor",   5, "Nos"],
        ["x", "Garbage",  10, "Nos"],   # not numeric → must be skipped
    ]
    path = _write_xlsx(tmp_path / "textsl.xlsx", {"Buyer_BOQ": rows})
    r = parse_boq_excel(path, original_filename="textsl.xlsx")
    assert [i.description for i in r.items] == ["Masks", "Gloves", "Monitor"]


def test_parse_boq_xlsx_no_boq_sheet_detected(tmp_path):
    # Sheet name is not BOQ-ish AND no header-like row inside.
    rows = [["foo", "bar"], ["baz", "qux"]]
    path = _write_xlsx(tmp_path / "wrong.xlsx", {"Sheet1": rows})
    r = parse_boq_excel(path, original_filename="wrong.xlsx")
    assert r.items == []
    assert any(w.startswith("no_boq_sheet_detected") for w in r.doc_warnings)


def test_parse_boq_xlsx_numeric_desc_row_skipped(tmp_path):
    """A row whose description cell is a NUMBER (e.g. the column-ordinal row
    in GeM/PFMS templates) must not be treated as a priced row even if its
    Sl.No. and Estimated Rate cells are numeric."""
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        [1, 2, 3, 4, 5],       # column-ordinal row (desc is NUMBER) — must skip
        [1, "Real item", 10, "Nos", 100.0],
    ]
    path = _write_xlsx(tmp_path / "ordinal.xlsx", {"BoQ1": rows})
    r = parse_boq_excel(path, original_filename="ordinal.xlsx")
    assert len(r.items) == 1
    assert r.items[0].description == "Real item"


def test_parse_boq_xlsx_missing_qty_or_unit_warns_per_row(tmp_path):
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        [1, "No qty row",   "",   "Nos", 50.0],
        [2, "No unit row",  10,   "",    60.0],
    ]
    path = _write_xlsx(tmp_path / "partial.xlsx", {"BoQ1": rows})
    r = parse_boq_excel(path, original_filename="partial.xlsx")
    assert len(r.items) == 2
    assert "missing_quantity" in r.items[0].warnings
    assert r.items[0].quantity is None
    assert "missing_unit" in r.items[1].warnings
    assert r.items[1].unit is None


def test_extract_excel_metadata_returns_sheet_summary(tmp_path):
    rows = [["Sl. No.", "Item Description", "Estimated Rate"], [1, "x", 10]]
    path = _write_xlsx(tmp_path / "meta.xlsx", {"BoQ1": rows, "Notes": [["anything"]]})
    meta = extract_excel_metadata(path)
    assert meta["format"] == "xlsx"
    names = {s["name"] for s in meta["sheets"]}
    assert names == {"BoQ1", "Notes"}


# ---- Golden Demo regression (local-only, gitignored real file) ------------


@pytest.mark.skipif(not _GOLDEN_XLS.exists(),
                    reason=".xls fixture not present (gitignored real tender PDF)")
def test_golden_demo_xls_extracts_exactly_48_priced_rows():
    """Uses the real IIT BHU Golden Demo workbook if it's present locally.
    Not committed; test skips silently in CI or on a fresh clone."""
    r = parse_boq_excel(_GOLDEN_XLS, original_filename="BOQ_964851.xls")
    assert len(r.items) == 48, f"Expected 48 priced rows, got {len(r.items)}"
    # Spot checks pinned from the Nov 27 read-only inspection.
    by_excel_row = {it.source_ref["excel_row"]: it for it in r.items}
    assert by_excel_row[14].source_ref["estimated_rate"] == "1704.0"
    assert by_excel_row[14].source_ref["estimated_total_amount"] == "259008.0"
    assert by_excel_row[71].source_ref["estimated_rate"] == "285000.0"
    assert by_excel_row[71].source_ref["estimated_total_amount"] == "570000.0"
    assert by_excel_row[72].source_ref["estimated_rate"] == "2500.0"
    # 12 parent rows skipped with an honest doc-warning.
    assert any(w.startswith("skipped_parent_rows:12") for w in r.doc_warnings)
    # Every item carries filename + sheet + a BA/BB total cell letter.
    assert all(it.source_ref["sheet"] == "BoQ1" for it in r.items)
    assert all("total_amount" in it.source_ref["cells"] for it in r.items)


# ---- HTTP-level end-to-end against the Golden Demo .xls --------------------


@pytest.mark.skipif(not _GOLDEN_XLS.exists(),
                    reason=".xls fixture not present (gitignored real tender)")
def test_http_upload_extract_parse_golden_demo_xls_persists_48_items(
    client, v2_buyer_client, db_session, storage_root,
):
    """End-to-end over the real HTTP surface: POST /documents, /extract,
    /parse-items; then read BoqItem rows directly from the test DB session
    and verify the acceptance criteria (48 rows, 12 parent rows skipped,
    source-cell refs present, idempotence)."""
    from uuid import UUID
    from sqlalchemy import select
    from app.models.boq_item import BoqItem
    from app.models.document import Document, DocumentParseStatus, DocumentType

    # Scratch project
    proj = v2_buyer_client.post("/projects", json={"name": "golden-xls-e2e"})
    assert proj.status_code == 201
    pid = proj.json()["id"]

    # Upload the real .xls via multipart/form-data — the test's storage_root
    # fixture intercepts the write so the real file is not modified.
    upload = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("BOQ_golden.xls",
                        _GOLDEN_XLS.read_bytes(),
                        "application/vnd.ms-excel")},
    )
    assert upload.status_code == 201, upload.text
    doc = upload.json()
    assert doc["filename"] == "BOQ_golden.xls"
    assert doc["storage_ref"].endswith(".xls")
    assert doc["parse_status"] == "pending"

    # /extract — Excel branch: parse_status flips to 'parsed' via the metadata
    # extractor; page_count + chars_extracted stay null.
    ex = v2_buyer_client.post(f"/documents/{doc['id']}/extract")
    assert ex.status_code == 200, ex.text
    ex_body = ex.json()
    assert ex_body["parse_status"] == "parsed"
    assert ex_body["page_count"] is None
    assert ex_body["chars_extracted"] is None

    # /parse-items — Excel BOQ branch: expect exactly 48 persisted items.
    parse = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert parse.status_code == 200, parse.text
    parse_body = parse.json()
    assert parse_body["document_type"] == "boq"
    assert parse_body["items_count"] == 48, parse_body
    assert any(w.startswith("skipped_parent_rows:12")
               for w in parse_body["doc_warnings"])

    # Read back BoqItem rows directly.
    rows = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
                       .order_by(BoqItem.line_no)
    ).all()
    assert len(rows) == 48
    # Source-cell refs present on every row; sheet is BoQ1; excel_row is a
    # positive integer in the data range (>11).
    for r in rows:
        assert r.source_ref["sheet"] == "BoQ1"
        assert r.source_ref["filename"] == "BOQ_golden.xls"
        assert r.source_ref["excel_row"] > 11
        assert "cells" in r.source_ref
        assert set(r.source_ref["cells"]).issuperset(
            {"description", "quantity", "unit", "estimated_rate", "total_amount"}
        )
    # Representative cell-value checks pinned from the Nov 27 read-only probe.
    by_er = {r.source_ref["excel_row"]: r for r in rows}
    assert by_er[14].source_ref["estimated_rate"] == "1704.0"
    assert by_er[14].source_ref["estimated_total_amount"] == "259008.0"
    assert by_er[71].source_ref["estimated_rate"] == "285000.0"
    assert by_er[72].source_ref["estimated_rate"] == "2500.0"

    # Idempotence: a second /parse-items call must still result in exactly 48
    # rows for this document (no duplicates).
    parse2 = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert parse2.status_code == 200, parse2.text
    assert parse2.json()["items_count"] == 48
    rows2 = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert len(rows2) == 48, f"re-parse produced {len(rows2)} rows (expected 48)"


@pytest.mark.skipif(not _GOLDEN_XLS.exists(),
                    reason=".xls fixture not present (gitignored real tender)")
def test_http_parse_items_excel_doc_requires_parsed_status(client, v2_buyer_client):
    """/parse-items without a prior /extract returns 409 — the existing
    pre-condition must still apply to Excel documents."""
    proj = v2_buyer_client.post("/projects", json={"name": "golden-xls-409"})
    pid = proj.json()["id"]
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("BOQ_golden.xls", _GOLDEN_XLS.read_bytes(),
                        "application/vnd.ms-excel")},
    )
    resp = v2_buyer_client.post(f"/documents/{up.json()['id']}/parse-items")
    assert resp.status_code == 409
