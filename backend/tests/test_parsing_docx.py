"""DOCX BOQ extraction tests (synthetic fixtures + HTTP E2E).

python-docx synthesises fixtures in-memory so no real DOCX is committed.
Real-world DOCX compatibility remains unverified until a procurement
sample arrives — explicitly flagged in PROJECT_STATUS.md.
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document as DocxDocument

from app.services.parsing import ParseError
from app.services.parsing_docx import (
    extract_docx_metadata,
    parse_boq_docx,
)


# ---- Helpers ---------------------------------------------------------------


def _make_docx(path: Path, tables: list[list[list[str]]], paragraphs: list[str] | None = None) -> Path:
    """Write a .docx with each entry in ``tables`` producing one Word table."""
    d = DocxDocument()
    for text in (paragraphs or []):
        d.add_paragraph(text)
    for table_rows in tables:
        if not table_rows:
            continue
        t = d.add_table(rows=len(table_rows), cols=max(len(r) for r in table_rows))
        for r_idx, row in enumerate(table_rows):
            for c_idx, cell in enumerate(row):
                t.rows[r_idx].cells[c_idx].text = str(cell)
    d.save(str(path))
    return path


# ---- Happy path ------------------------------------------------------------


def test_parse_boq_docx_single_table_extracts_priced_rows(tmp_path):
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate", "Total Amount"],
        ["1", "Wiring parent", "", "", "", ""],                 # parent
        ["1", "Light point A", "10", "Nos", "100", "1000"],
        ["1", "Light point B", "20", "Nos", "150", "3000"],
        ["", "", "", "", "", ""],                               # blank spacer
        ["2", "Cable 2.5mm", "500", "Mtr", "20", "10000"],
    ]
    p = _make_docx(tmp_path / "boq.docx", [rows])
    r = parse_boq_docx(p, original_filename="boq.docx")

    assert [i.description for i in r.items] == [
        "Light point A", "Light point B", "Cable 2.5mm",
    ]
    assert [i.quantity for i in r.items] == [Decimal("10"), Decimal("20"), Decimal("500")]
    assert [i.unit for i in r.items] == ["Nos", "Nos", "Mtr"]
    assert [i.source_ref["estimated_rate"] for i in r.items] == ["100", "150", "20"]
    assert any(w.startswith("skipped_parent_rows:1") for w in r.doc_warnings)


def test_parse_boq_docx_source_evidence_shape(tmp_path):
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        ["1", "First", "10", "Nos", "100"],
    ]
    p = _make_docx(tmp_path / "evid.docx", [rows])
    r = parse_boq_docx(p, original_filename="evid.docx")
    first = r.items[0]
    assert first.source_ref["filename"] == "evid.docx"
    assert first.source_ref["sheet"] == "table_0"
    assert first.source_ref["docx_table"] == 0
    assert first.source_ref["docx_row"] == 1
    assert first.source_ref["cells"]["description"] == "table_0 R1 C1"
    assert first.source_ref["cells"]["quantity"] == "table_0 R1 C2"
    assert first.source_ref["cells"]["estimated_rate"] == "table_0 R1 C4"
    assert first.source_ref["columns"]["desc"] == "Item Description"


# ---- Multiple tables -------------------------------------------------------


def test_parse_boq_docx_multiple_tables_each_with_headers_are_concatenated(tmp_path):
    """Two tables, each a valid BOQ fragment, contribute their priced rows
    in document order. line_no runs 1..N across all tables."""
    t1 = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        ["1", "Alpha", "10", "Nos", "100"],
        ["2", "Beta", "5", "Nos", "200"],
    ]
    t2 = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        ["1", "Gamma", "7", "Nos", "300"],
    ]
    p = _make_docx(tmp_path / "multi.docx", [t1, t2])
    r = parse_boq_docx(p, original_filename="multi.docx")
    assert [i.description for i in r.items] == ["Alpha", "Beta", "Gamma"]
    assert [i.source_ref["docx_table"] for i in r.items] == [0, 0, 1]
    assert [i.line_no for i in r.items] == [1, 2, 3]


def test_parse_boq_docx_table_without_headers_is_ignored(tmp_path):
    """A table that's not a BOQ (no recognised headers) must be ignored —
    it must NOT contaminate priced rows."""
    boq_table = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        ["1", "Real item", "10", "Nos", "100"],
    ]
    metadata_table = [
        ["Tender Authority", "IIT BHU"],
        ["Contract No", "ET-39/2026-27"],
    ]
    # BOQ first, then metadata table
    p = _make_docx(tmp_path / "mix.docx", [boq_table, metadata_table])
    r = parse_boq_docx(p, original_filename="mix.docx")
    assert [i.description for i in r.items] == ["Real item"]


# ---- Merged cells ----------------------------------------------------------


def test_parse_boq_docx_merged_cells_are_deduped(tmp_path):
    """Horizontally merged cells in python-docx replicate their text across
    every spanned cell. The parser must not count the merged text as multiple
    cell values when mapping columns."""
    d = DocxDocument()
    t = d.add_table(rows=3, cols=5)
    # Row 0: header
    headers = ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"]
    for i, h in enumerate(headers):
        t.rows[0].cells[i].text = h
    # Row 1: data with the first two columns MERGED (merged cells carry same
    # text; dedupe should empty the duplicate).
    t.rows[1].cells[0].text = "1"
    t.rows[1].cells[1].text = "Merged description"
    t.rows[1].cells[0].merge(t.rows[1].cells[1])
    t.rows[1].cells[2].text = "10"
    t.rows[1].cells[3].text = "Nos"
    t.rows[1].cells[4].text = "100"
    # Row 2: unmerged control row
    t.rows[2].cells[0].text = "2"
    t.rows[2].cells[1].text = "Unmerged"
    t.rows[2].cells[2].text = "5"
    t.rows[2].cells[3].text = "Nos"
    t.rows[2].cells[4].text = "50"
    p = tmp_path / "merged.docx"
    d.save(str(p))

    r = parse_boq_docx(p, original_filename="merged.docx")
    # The merged-row's Sl.No. cell should reflect the merged anchor text,
    # which in python-docx becomes "1 Merged description" on BOTH cells.
    # The Description column (col 1) now reads blank after dedupe, so the
    # row fails the has_desc check and is skipped — honest behaviour (the
    # workbook is ambiguous), not a crash. The control row still comes
    # through.
    assert [i.description for i in r.items] == ["Unmerged"]


# ---- Malformed / edge cases -----------------------------------------------


def test_parse_boq_docx_rejects_legacy_doc_extension(tmp_path):
    p = tmp_path / "legacy.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0 fake OLE2")
    with pytest.raises(ParseError, match="legacy_doc_not_supported:save_as_docx"):
        parse_boq_docx(p, original_filename="legacy.doc")


def test_parse_boq_docx_rejects_other_extension(tmp_path):
    p = tmp_path / "foo.txt"
    p.write_text("hi")
    with pytest.raises(ParseError, match="unsupported_docx_extension"):
        parse_boq_docx(p, original_filename="foo.txt")


def test_parse_boq_docx_paragraph_only_returns_empty_with_warning(tmp_path):
    p = tmp_path / "words.docx"
    _make_docx(p, tables=[], paragraphs=["Just a tender notice.", "No BOQ table here."])
    r = parse_boq_docx(p, original_filename="words.docx")
    assert r.items == []
    assert any(w == "unsupported_boq_layout:no_tables_in_docx" for w in r.doc_warnings)


def test_parse_boq_docx_tables_present_but_no_headers_warns(tmp_path):
    rows = [["foo", "bar"], ["baz", "qux"]]
    p = _make_docx(tmp_path / "nohdr.docx", [rows])
    r = parse_boq_docx(p, original_filename="nohdr.docx")
    assert r.items == []
    assert any(w == "unsupported_boq_layout:no_table_with_headers" for w in r.doc_warnings)


def test_parse_boq_docx_corrupt_file_raises_parse_error(tmp_path):
    p = tmp_path / "corrupt.docx"
    p.write_bytes(b"not a real docx")
    with pytest.raises(ParseError, match="open_failed"):
        parse_boq_docx(p, original_filename="corrupt.docx")


def test_parse_boq_docx_missing_qty_or_unit_warns_per_row(tmp_path):
    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate"],
        ["1", "No qty",  "",   "Nos", "50"],
        ["2", "No unit", "10", "",    "60"],
    ]
    p = _make_docx(tmp_path / "partial.docx", [rows])
    r = parse_boq_docx(p, original_filename="partial.docx")
    assert len(r.items) == 2
    assert "missing_quantity" in r.items[0].warnings
    assert "missing_unit" in r.items[1].warnings


def test_extract_docx_metadata_shape(tmp_path):
    p = _make_docx(
        tmp_path / "meta.docx",
        [[["Sl. No.", "Item Description", "Estimated Rate"], ["1", "x", "10"]]],
        paragraphs=["Hello", "World"],
    )
    meta = extract_docx_metadata(p)
    assert meta["format"] == "docx"
    assert meta["table_count"] == 1
    assert meta["paragraph_count"] >= 2


def test_extract_docx_metadata_rejects_doc(tmp_path):
    p = tmp_path / "legacy.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(ParseError, match="legacy_doc_not_supported"):
        extract_docx_metadata(p)


# ---- HTTP E2E incl. idempotence --------------------------------------------


def _docx_bytes(tmp_path: Path, rows: list[list[str]]) -> bytes:
    p = _make_docx(tmp_path / "e2e.docx", [rows])
    return p.read_bytes()


def test_http_upload_extract_parse_docx_persists_and_is_idempotent(
    client, v2_buyer_client, db_session, tmp_path,
):
    from uuid import UUID
    from sqlalchemy import select
    from app.models.boq_item import BoqItem

    rows = [
        ["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate", "Total Amount"],
        ["1", "Wiring parent", "", "", "", ""],
        ["1", "Light point A", "10", "Nos", "100", "1000"],
        ["2", "Cable 2.5mm", "500", "Mtr", "20", "10000"],
        ["3", "Earth pit", "2", "Nos", "7500", "15000"],
    ]

    proj = v2_buyer_client.post("/projects", json={"name": "docx-e2e"})
    pid = proj.json()["id"]

    upload = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("boq.docx", _docx_bytes(tmp_path, rows),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()["id"]
    assert upload.json()["storage_ref"].endswith(".docx")

    ex = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert ex.status_code == 200, ex.text
    assert ex.json()["parse_status"] == "parsed"

    parse = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert parse.status_code == 200, parse.text
    body = parse.json()
    assert body["items_count"] == 3  # 3 priced + 1 parent skipped
    assert any(w.startswith("skipped_parent_rows:1") for w in body["doc_warnings"])

    rows_db = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc_id))
    ).all()
    assert len(rows_db) == 3
    for r in rows_db:
        assert r.source_ref["sheet"] == "table_0"
        assert r.source_ref["filename"] == "boq.docx"

    # Re-parse — still 3 rows, no duplicates.
    parse2 = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert parse2.status_code == 200
    assert parse2.json()["items_count"] == 3
    rows_db2 = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc_id))
    ).all()
    assert len(rows_db2) == 3


def test_http_doc_upload_extract_returns_legacy_doc_message(client, v2_buyer_client, tmp_path):
    proj = v2_buyer_client.post("/projects", json={"name": "doc-legacy"})
    pid = proj.json()["id"]
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("legacy.doc", b"\xd0\xcf\x11\xe0 fake", "application/msword")},
    )
    assert up.status_code == 201
    ex = v2_buyer_client.post(f"/documents/{up.json()['id']}/extract")
    assert ex.status_code == 200
    body = ex.json()
    assert body["parse_status"] == "failed"
    assert body["extraction_error"] == "legacy_doc_not_supported:save_as_docx"
