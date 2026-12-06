"""CSV BOQ extraction — unit + HTTP-level idempotence tests."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from app.services.parsing import ParseError
from app.services.parsing_csv import (
    extract_csv_metadata,
    parse_boq_csv,
)


def _write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding, newline="")
    return path


# ---- Encoding --------------------------------------------------------------


def test_parse_boq_csv_utf8(tmp_path):
    p = _write(tmp_path / "plain.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate\n"
               "1,Light point,10,Nos,100\n")
    r = parse_boq_csv(p, original_filename="plain.csv")
    assert [i.description for i in r.items] == ["Light point"]
    assert r.items[0].quantity == Decimal("10")
    assert r.items[0].unit == "Nos"
    assert r.items[0].source_ref["estimated_rate"] == "100"


def test_parse_boq_csv_utf8_bom(tmp_path):
    """Excel-exported CSVs ship with a UTF-8 BOM; must not corrupt the first
    header label."""
    p = _write(tmp_path / "bom.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate\n"
               "1,Cable 2.5mm,500,Mtr,20\n",
               encoding="utf-8-sig")
    r = parse_boq_csv(p, original_filename="bom.csv")
    assert len(r.items) == 1
    assert r.items[0].description == "Cable 2.5mm"


def test_parse_boq_csv_unicode_values(tmp_path):
    p = _write(tmp_path / "u.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate\n"
               "1,LED bulb 230V ≥ 9W,20,Nos,45\n")
    r = parse_boq_csv(p, original_filename="u.csv")
    assert r.items[0].description == "LED bulb 230V ≥ 9W"


# ---- Parent / unpriced / empty row skipping --------------------------------


def test_parse_boq_csv_skips_parent_and_blank_rows(tmp_path):
    p = _write(tmp_path / "mix.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate,Total Amount\n"
               "1,Wiring parent,,,,\n"            # parent — no rate
               "1,Light point A,10,Nos,100,1000\n"
               "1,Light point B,20,Nos,150,3000\n"
               ",,,,,\n"                         # blank spacer
               "2,Cable parent,,,,\n"            # parent — no rate
               "2,Cable 2.5mm,500,Mtr,20,10000\n")
    r = parse_boq_csv(p, original_filename="mix.csv")
    assert [i.description for i in r.items] == [
        "Light point A", "Light point B", "Cable 2.5mm",
    ]
    assert [i.line_no for i in r.items] == [1, 2, 3]
    assert any(w.startswith("skipped_parent_rows:2") for w in r.doc_warnings)


def test_parse_boq_csv_missing_qty_or_unit_warns_per_row(tmp_path):
    p = _write(tmp_path / "partial.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate\n"
               "1,No qty row,,Nos,50\n"
               "2,No unit row,10,,60\n")
    r = parse_boq_csv(p, original_filename="partial.csv")
    assert len(r.items) == 2
    assert "missing_quantity" in r.items[0].warnings
    assert r.items[0].quantity is None
    assert "missing_unit" in r.items[1].warnings
    assert r.items[1].unit is None


def test_parse_boq_csv_commas_in_numbers_are_accepted(tmp_path):
    p = _write(tmp_path / "commas.csv",
               'Sl. No.,Item Description,Quantity,Units,Estimated Rate,Total Amount\n'
               '1,Big item,"1,200","Mtr","1,500.50","1,800,600"\n')
    r = parse_boq_csv(p, original_filename="commas.csv")
    assert r.items[0].quantity == Decimal("1200")
    assert r.items[0].source_ref["estimated_rate"] == "1500.50"
    assert r.items[0].source_ref["estimated_total_amount"] == "1800600"


# ---- Source evidence -------------------------------------------------------


def test_parse_boq_csv_source_ref_shape(tmp_path):
    p = _write(tmp_path / "ev.csv",
               "Sl. No.,Item Description,Quantity,Units,Estimated Rate,Total Amount\n"
               "1,First row,10,Nos,100,1000\n"
               "2,Second row,5,Nos,200,1000\n")
    r = parse_boq_csv(p, original_filename="ev.csv")
    first = r.items[0]
    assert first.source_ref["filename"] == "ev.csv"
    assert first.source_ref["csv_row"] == 2       # 1-based: header row=1, first data row=2
    assert first.source_ref["cells"]["description"] == "B2"
    assert first.source_ref["cells"]["quantity"] == "C2"
    assert first.source_ref["cells"]["estimated_rate"] == "E2"
    assert first.source_ref["cells"]["total_amount"] == "F2"
    assert first.source_ref["columns"]["desc"] == "Item Description"
    assert first.source_ref["columns"]["estimated_rate"] == "Estimated Rate"


# ---- Malformed / missing headers / empty ----------------------------------


def test_parse_boq_csv_missing_required_header_returns_empty_with_warning(tmp_path):
    p = _write(tmp_path / "noheader.csv",
               "Sl. No.,Item Description,Quantity,Units\n"   # missing Estimated Rate
               "1,x,10,Nos\n")
    r = parse_boq_csv(p, original_filename="noheader.csv")
    assert r.items == []
    assert any("missing_header_columns" in w and "estimated_rate" in w
               for w in r.doc_warnings)


def test_parse_boq_csv_empty_file_returns_empty_with_warning(tmp_path):
    p = _write(tmp_path / "empty.csv", "")
    r = parse_boq_csv(p, original_filename="empty.csv")
    assert r.items == []
    assert "empty_csv" in r.doc_warnings


def test_parse_boq_csv_no_header_row_returns_empty_with_warning(tmp_path):
    p = _write(tmp_path / "junk.csv", "apples,oranges\nred,orange\nripe,ripe\n")
    r = parse_boq_csv(p, original_filename="junk.csv")
    assert r.items == []
    assert any(w.startswith("unsupported_boq_layout") for w in r.doc_warnings)


def test_parse_boq_csv_unknown_extension_raises(tmp_path):
    p = _write(tmp_path / "foo.txt", "a,b\n1,2\n")
    with pytest.raises(ParseError, match="unsupported_csv_extension"):
        parse_boq_csv(p)


def test_extract_csv_metadata_shape(tmp_path):
    p = _write(tmp_path / "meta.csv",
               "Sl. No.,Item Description,Estimated Rate\n1,x,10\n")
    meta = extract_csv_metadata(p)
    assert meta["format"] == "csv"
    assert meta["encoding"] == "utf-8-sig"
    assert meta["row_count"] == 2
    assert meta["max_col_count"] == 3


# ---- HTTP-level E2E incl. idempotence --------------------------------------


def _golden_csv(tmp_path: Path) -> bytes:
    content = (
        "Sl. No.,Item Description,Quantity,Units,Estimated Rate,Total Amount\n"
        "1,Wiring parent,,,,\n"
        "1,Wiring light point A,10,Nos,100,1000\n"
        "1,Wiring light point B,20,Nos,150,3000\n"
        "2,Cable parent,,,,\n"
        "2,Cable 2.5mm,500,Mtr,20,10000\n"
        "3,Earth pit,2,Nos,7500,15000\n"
    )
    p = tmp_path / "boq.csv"
    p.write_text(content, encoding="utf-8")
    return p.read_bytes()


def test_http_upload_extract_parse_csv_persists_items_and_is_idempotent(
    client, v2_buyer_client, db_session, tmp_path,
):
    from uuid import UUID
    from sqlalchemy import select
    from app.models.boq_item import BoqItem

    proj = v2_buyer_client.post("/projects", json={"name": "csv-e2e"})
    assert proj.status_code == 201
    pid = proj.json()["id"]

    upload = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("boq.csv", _golden_csv(tmp_path), "text/csv")},
    )
    assert upload.status_code == 201, upload.text
    doc = upload.json()
    assert doc["storage_ref"].endswith(".csv")
    assert doc["parse_status"] == "pending"

    ex = v2_buyer_client.post(f"/documents/{doc['id']}/extract")
    assert ex.status_code == 200, ex.text
    assert ex.json()["parse_status"] == "parsed"

    parse = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert parse.status_code == 200, parse.text
    body = parse.json()
    assert body["items_count"] == 4         # 3 wiring/cable + 1 earth pit; 2 parents skipped
    assert any(w.startswith("skipped_parent_rows:2") for w in body["doc_warnings"])

    rows = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert len(rows) == 4
    for r in rows:
        assert r.source_ref["sheet"] == "csv"
        assert r.source_ref["filename"] == "boq.csv"
        assert "cells" in r.source_ref

    # Idempotent re-parse: still 4 rows.
    parse2 = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert parse2.status_code == 200
    assert parse2.json()["items_count"] == 4
    rows2 = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert len(rows2) == 4
