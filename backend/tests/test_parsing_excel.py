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
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units"],  # no Estimated Rate
        [1, "Something", 10, "Nos"],
    ]
    path = _write_xlsx(tmp_path / "noheader.xlsx", {"BoQ1": rows})
    r = parse_boq_excel(path, original_filename="noheader.xlsx")
    assert r.items == []
    assert any("missing_header_columns" in w and "estimated_rate" in w for w in r.doc_warnings)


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
    client, db_session, storage_root,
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
    proj = client.post("/projects", json={"name": "golden-xls-e2e"})
    assert proj.status_code == 201
    pid = proj.json()["id"]

    # Upload the real .xls via multipart/form-data — the test's storage_root
    # fixture intercepts the write so the real file is not modified.
    upload = client.post(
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
    ex = client.post(f"/documents/{doc['id']}/extract")
    assert ex.status_code == 200, ex.text
    ex_body = ex.json()
    assert ex_body["parse_status"] == "parsed"
    assert ex_body["page_count"] is None
    assert ex_body["chars_extracted"] is None

    # /parse-items — Excel BOQ branch: expect exactly 48 persisted items.
    parse = client.post(f"/documents/{doc['id']}/parse-items")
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
    parse2 = client.post(f"/documents/{doc['id']}/parse-items")
    assert parse2.status_code == 200, parse2.text
    assert parse2.json()["items_count"] == 48
    rows2 = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert len(rows2) == 48, f"re-parse produced {len(rows2)} rows (expected 48)"


@pytest.mark.skipif(not _GOLDEN_XLS.exists(),
                    reason=".xls fixture not present (gitignored real tender)")
def test_http_parse_items_excel_doc_requires_parsed_status(client):
    """/parse-items without a prior /extract returns 409 — the existing
    pre-condition must still apply to Excel documents."""
    proj = client.post("/projects", json={"name": "golden-xls-409"})
    pid = proj.json()["id"]
    up = client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("BOQ_golden.xls", _GOLDEN_XLS.read_bytes(),
                        "application/vnd.ms-excel")},
    )
    resp = client.post(f"/documents/{up.json()['id']}/parse-items")
    assert resp.status_code == 409
