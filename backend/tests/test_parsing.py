"""Tests for POST /documents/{id}/parse-items — structured BOQ / quote parsing."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


def _clear_suppliers(db_session) -> None:
    """Delete any pre-existing Supplier rows inside the test's SAVEPOINT.

    The live DB may carry operator-seeded rows (Volteq / Northstar / Meridian)
    that would otherwise token-subset-match the synthetic PDFs and produce
    ambiguity. The delete is scoped to this test's nested transaction and
    rolls back on teardown — the live rows survive.
    """
    db_session.query(Supplier).delete()
    db_session.flush()

DATASET_PDF_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source" / "pdf"
)


def _create_project(v2_buyer_client, name: str = "Parse test") -> dict:
    resp = v2_buyer_client.post("/projects", json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _upload_and_extract(client, v2_buyer_client, project_id: str, filename: str, doc_type: str) -> str:
    pdf_bytes = (DATASET_PDF_DIR / filename).read_bytes()
    assert pdf_bytes, f"synthetic PDF {filename} missing"
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    ex = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert ex.status_code == 200, ex.text
    assert ex.json()["parse_status"] == "parsed"
    return doc_id


# ---- Happy paths -------------------------------------------------------------


def test_parse_boq_pdf_produces_15_items_with_source_refs(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client, name="BOQ parse")
    doc_id = _upload_and_extract(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")

    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["document_type"] == "boq"
    assert body["items_count"] == 15
    assert body["doc_warnings"] == []

    rows = (
        db_session.scalars(
            select(BoqItem)
            .where(BoqItem.source_document_id == uuid.UUID(doc_id))
            .order_by(BoqItem.line_no)
        )
        .all()
    )
    assert len(rows) == 15

    # Row 1 — MCCB 100A
    first = rows[0]
    assert first.line_no == 1
    assert first.item_code == "BOQ-001"
    assert first.description is not None and "MCCB 100A 4P 36kA" in first.description
    assert first.quantity == Decimal("8")
    assert first.unit == "nos"
    # Source reference is present and 1-based.
    assert first.source_ref["page_no"] >= 1
    assert first.source_ref["line_no"] == 1

    # Cable row — quantity 500, unit "metre"
    cable = next(r for r in rows if r.item_code == "BOQ-006")
    assert cable.quantity == Decimal("500")
    assert cable.unit == "metre"

    # Every row has a code + description; no fabricated values.
    assert all(r.item_code and r.description for r in rows)


def test_parse_quotation_pdf_captures_prices_lead_warranty_exclusions(client, v2_buyer_client, db_session):
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Quote parse (Volteq)")
    # Supplier-matching is covered by dedicated tests below; register the
    # supplier here so the generic parsing check sees a clean doc_warnings list.
    sup = v2_buyer_client.post(
        "/suppliers",
        json={"name": "Volteq Switchgear Pvt. Ltd. (SYNTHETIC)"},
    )
    assert sup.status_code == 201
    doc_id = _upload_and_extract(client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation")

    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["document_type"] == "quotation"
    assert body["items_count"] == 15
    assert body["quotation_ref"] == "VOLTEQ-Q-2026-087"
    assert body["currency"] == "INR"
    assert body["doc_warnings"] == []

    rows = (
        db_session.scalars(
            select(QuoteItem)
            .where(QuoteItem.source_document_id == uuid.UUID(doc_id))
            .order_by(QuoteItem.line_no)
        )
        .all()
    )
    assert len(rows) == 15

    # Row 1 — MCCB 100A at INR 12,500 with 5% discount, 4w lead, 24m warranty.
    r1 = rows[0]
    assert r1.quotation_ref == "VOLTEQ-Q-2026-087"
    assert r1.unit_price == Decimal("12500")
    assert r1.currency == "INR"
    assert r1.quantity == Decimal("8")
    assert r1.unit == "nos"
    assert r1.discount_pct == Decimal("5")
    assert r1.lead_time_weeks == 4
    assert r1.warranty_months == 24
    # Derived line total (pre-discount, pre-tax) = qty * unit_price
    assert r1.line_total == Decimal("100000.0000")

    # Row 6 — deliberate HIGH-outlier cable price (INR 450.00 / m)
    r6 = rows[5]
    assert r6.unit_price == Decimal("450")
    assert r6.quantity == Decimal("500")
    # Scope exclusion captured
    assert r6.exclusions is not None and "Glands, lugs" in r6.exclusions

    # Tax captured from quotation header ("18% GST")
    assert all(r.tax_pct == Decimal("18") for r in rows)


def test_parse_northstar_quote_flags_coil_unit_mismatch(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client, name="Quote parse (Northstar)")
    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_northstar.pdf", "quotation",
    )

    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Northstar skips BOQ-015 → 14 items on this quotation
    assert body["items_count"] == 14
    assert body["currency"] == "INR"

    rows = (
        db_session.scalars(
            select(QuoteItem)
            .where(QuoteItem.source_document_id == uuid.UUID(doc_id))
            .order_by(QuoteItem.line_no)
        )
        .all()
    )
    # Line 6 — Northstar quotes the cable in "coil" (1 coil = 500 m)
    row6 = next(r for r in rows if r.line_no == 6)
    assert row6.unit == "coil"
    assert row6.quantity == Decimal("1")
    # Validation: unit is non-standard → warning present
    assert row6.warnings is not None
    assert any(w.startswith("non_standard_unit:") for w in row6.warnings)


def test_parse_meridian_quote_captures_low_price_outlier(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client, name="Quote parse (Meridian)")
    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_meridian.pdf", "quotation",
    )

    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Meridian skips BOQ-004 (ACB) → 14 items
    assert body["items_count"] == 14

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    # The deliberate low-outlier capacitor bank is on line 13 at INR 215,000.
    r13 = next(r for r in rows if r.line_no == 13)
    assert r13.unit_price == Decimal("215000")
    assert r13.currency == "INR"
    assert r13.exclusions is not None and "Reactor" in r13.exclusions


# ---- Failure / edge paths ----------------------------------------------------


def test_parse_items_requires_parsed_status_returns_409(client, v2_buyer_client):
    proj = _create_project(v2_buyer_client, name="Un-extracted parse")
    pdf_bytes = (DATASET_PDF_DIR / "quotation_volteq.pdf").read_bytes()
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": proj["id"], "type": "quotation"},
        files={"file": ("quotation_volteq.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    # No /extract call — doc is still parse_status='pending'
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 409


def test_parse_items_on_datasheet_returns_400(client, v2_buyer_client):
    proj = _create_project(v2_buyer_client, name="Datasheet parse")
    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"],
        "datasheet_mccb_100a_4p_volteq.pdf", "datasheet",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 400


def test_parse_items_on_missing_document_returns_404(v2_buyer_client):
    resp = v2_buyer_client.post(f"/documents/{uuid.uuid4()}/parse-items")
    assert resp.status_code == 404


def test_parse_items_is_idempotent_on_repeat(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client, name="Idempotent parse")
    doc_id = _upload_and_extract(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")

    first = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert first.status_code == 200
    first_count = first.json()["items_count"]
    assert first_count == 15

    # A second call must not duplicate rows.
    second = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert second.status_code == 200
    assert second.json()["items_count"] == first_count

    rows = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert len(rows) == first_count

    # line_no values are the unique set 1..15
    assert sorted(r.line_no for r in rows) == list(range(1, 16))


# ---- Supplier linking (Task 5B) ----------------------------------------------


def test_parse_quote_sets_supplier_id_when_name_matches(client, v2_buyer_client, db_session):
    _clear_suppliers(db_session)
    """Exact normalized-name match → every parsed row carries the supplier UUID."""
    proj = _create_project(v2_buyer_client, name="Supplier match")
    sup = v2_buyer_client.post(
        "/suppliers",
        json={"name": "Volteq Switchgear Pvt. Ltd. (SYNTHETIC)"},
    )
    assert sup.status_code == 201
    supplier_id = sup.json()["id"]

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    assert resp.json()["doc_warnings"] == []

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert len(rows) == 15
    assert all(r.supplier_id is not None for r in rows), "every row must be linked"
    assert all(str(r.supplier_id) == supplier_id for r in rows)


def test_parse_quote_matches_supplier_even_with_different_corporate_suffix(
    client, v2_buyer_client, db_session,
):
    _clear_suppliers(db_session)
    """Normalization strips Pvt/Ltd/(SYNTHETIC), so a leaner name still matches."""
    proj = _create_project(v2_buyer_client, name="Suffix-stripped match")
    sup = v2_buyer_client.post("/suppliers", json={"name": "Volteq Switchgear"})
    assert sup.status_code == 201
    supplier_id = sup.json()["id"]

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    assert resp.json()["doc_warnings"] == []

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert all(str(r.supplier_id) == supplier_id for r in rows)


def test_parse_quote_leaves_supplier_id_null_when_supplier_unknown(
    client, v2_buyer_client, db_session,
):
    """Disjoint supplier tokens → supplier_id stays NULL + 'no_matching_supplier' warning."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Unknown supplier")
    # Register a supplier whose tokens are disjoint from the parsed name so
    # token-subset matching correctly rejects the link.
    other = v2_buyer_client.post("/suppliers", json={"name": "Northstar Electricals LLC"})
    assert other.status_code == 201

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert any(w.startswith("no_matching_supplier:") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert len(rows) == 15
    assert all(r.supplier_id is None for r in rows), "no supplier linked"

    # Verify no stray Supplier was auto-created.
    supplier_names = {
        s.name for s in db_session.scalars(select(Supplier)).all()
    }
    assert "Volteq Switchgear Pvt. Ltd. (SYNTHETIC)" not in supplier_names
    assert supplier_names == {"Northstar Electricals LLC"}


def test_parse_quote_leaves_supplier_id_null_when_match_is_ambiguous(
    client, v2_buyer_client, db_session,
):
    """Two existing suppliers both normalize to the same key → NULL + ambiguity warning."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Ambiguous supplier")
    r1 = v2_buyer_client.post("/suppliers", json={"name": "Volteq Switchgear Pvt. Ltd."})
    r2 = v2_buyer_client.post("/suppliers", json={"name": "Volteq Switchgear Limited"})
    assert r1.status_code == 201
    assert r2.status_code == 201

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert any(w.startswith("ambiguous_supplier_match:") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert len(rows) == 15
    assert all(r.supplier_id is None for r in rows)


def test_parse_quote_supplier_id_persists_across_repeated_extraction(
    client, v2_buyer_client, db_session,
):
    """Re-parse must keep the supplier_id linkage (no duplicates, no orphans)."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Repeat supplier link")
    sup = v2_buyer_client.post("/suppliers", json={"name": "Volteq Switchgear"})
    supplier_id = sup.json()["id"]

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    first = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert first.status_code == 200
    assert first.json()["items_count"] == 15

    second = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert second.status_code == 200
    assert second.json()["items_count"] == 15

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert len(rows) == 15
    assert all(str(r.supplier_id) == supplier_id for r in rows)


def test_parse_items_persists_warnings_list_format(client, v2_buyer_client, db_session):
    """Every row's warnings should be a list[str] (or None when clean)."""
    proj = _create_project(v2_buyer_client, name="Warnings format")
    doc_id = _upload_and_extract(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")

    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200

    rows = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    for r in rows:
        if r.warnings is not None:
            assert isinstance(r.warnings, list)
            assert all(isinstance(w, str) for w in r.warnings)


# ---- Supplier-link token-subset matching ------------------------------------


def test_parse_quote_links_short_registered_name_to_longer_parsed_name(
    client, v2_buyer_client, db_session,
):
    """Registered 'Volteq' must link to parsed 'Volteq Switchgear Pvt. Ltd. (SYNTHETIC)'."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Short-name link")
    sup = v2_buyer_client.post("/suppliers", json={"name": "Volteq"})
    assert sup.status_code == 201
    supplier_id = sup.json()["id"]

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert not any(w.startswith("no_matching_supplier") for w in warnings), warnings
    assert not any(w.startswith("ambiguous_supplier_match") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert rows and all(str(r.supplier_id) == supplier_id for r in rows)


def test_parse_quote_ambiguous_when_two_short_names_both_subset(
    client, v2_buyer_client, db_session,
):
    """Two registered suppliers both token-subsets of the parsed name → NULL + warning."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Subset ambiguity")
    assert v2_buyer_client.post("/suppliers", json={"name": "Volteq"}).status_code == 201
    assert v2_buyer_client.post("/suppliers", json={"name": "Switchgear"}).status_code == 201

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert any(w.startswith("ambiguous_supplier_match:") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert rows and all(r.supplier_id is None for r in rows)


def test_parse_quote_disjoint_name_does_not_match(client, v2_buyer_client, db_session):
    """'Acme' shares no tokens with 'Volteq Switchgear' → no_matching_supplier."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Disjoint name")
    assert v2_buyer_client.post("/suppliers", json={"name": "Acme"}).status_code == 201

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert any(w.startswith("no_matching_supplier:") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert rows and all(r.supplier_id is None for r in rows)


def test_parse_quote_exact_name_still_matches(client, v2_buyer_client, db_session):
    """Regression guard: full registered name identical to parsed tokens still links."""
    _clear_suppliers(db_session)
    proj = _create_project(v2_buyer_client, name="Exact match guard")
    sup = v2_buyer_client.post("/suppliers", json={"name": "Volteq Switchgear Pvt. Ltd."})
    assert sup.status_code == 201
    supplier_id = sup.json()["id"]

    doc_id = _upload_and_extract(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert resp.status_code == 200, resp.text
    warnings = resp.json()["doc_warnings"]
    assert not any(w.startswith("no_matching_supplier") for w in warnings), warnings

    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_id))
    ).all()
    assert rows and all(str(r.supplier_id) == supplier_id for r in rows)


# ---- Alternate-layout quotation PDF (buyer-authored) -------------------------
# Unit-level: these call parse_quotation directly on a synthesised PDF so they
# exercise the parser, header detection and metadata extraction without going
# through the API / DB. The three priced-row scenarios cover the real failure
# the "TEST-QUO-2026-001 / BTN" PDF surfaced.


def _build_alt_layout_quote_pdf(
    path: Path,
    *,
    with_prices_row3: bool,
    ref_label: str = "Quotation Ref:",
    currency_label: str | None = "Currency: BTN",
    date_label: str | None = "Date: 06-Dec-2026",
) -> None:
    """Write a minimal single-page quotation PDF with the user-reported layout.

    Columns: BOQ Line | Item Description | Qty | Unit | Unit Price (BTN) |
    Line Total (BTN) | Supplier Response / Notes.
    """
    import pymupdf

    doc = pymupdf.open()
    # Wide enough for the 7th column; PyMuPDF merges adjacent text into one
    # span when it is too close horizontally, so the gaps below are generous.
    page = doc.new_page(width=950, height=900)

    # Letterhead + metadata block (all above y=180 so the parser's header-meta
    # y-filter captures it).
    page.insert_text((40, 50), "Demo Supplier Ltd.")
    page.insert_text((40, 90), f"{ref_label} TEST-QUO-2026-001")
    if currency_label:
        page.insert_text((40, 110), currency_label)
    if date_label:
        page.insert_text((40, 130), date_label)

    # Header row (same y — detection groups by rounded y0).
    header_y = 200
    cols_x = {
        "line":  30,
        "desc":  140,
        "qty":   380,
        "unit":  440,
        "price": 500,
        "total": 620,
        "notes": 740,
    }
    page.insert_text((cols_x["line"],  header_y), "BOQ Line")
    page.insert_text((cols_x["desc"],  header_y), "Item Description")
    page.insert_text((cols_x["qty"],   header_y), "Qty")
    page.insert_text((cols_x["unit"],  header_y), "Unit")
    page.insert_text((cols_x["price"], header_y), "Unit Price (BTN)")
    page.insert_text((cols_x["total"], header_y), "Line Total (BTN)")
    page.insert_text((cols_x["notes"], header_y), "Supplier Response / Notes")

    def row(y: int, line: str, desc: str, qty: str, unit: str,
            price: str | None, total: str | None, notes: str = "") -> None:
        page.insert_text((cols_x["line"], y), line)
        page.insert_text((cols_x["desc"], y), desc)
        page.insert_text((cols_x["qty"],  y), qty)
        page.insert_text((cols_x["unit"], y), unit)
        if price:
            page.insert_text((cols_x["price"], y), price)
        if total:
            page.insert_text((cols_x["total"], y), total)
        if notes:
            page.insert_text((cols_x["notes"], y), notes)

    row(250, "1", "Bon drills set - Large", "6", "Set", "185,000.00", "1,110,000.00")
    row(290, "2", "Bon drills set - Small", "6", "Set", "142,000.00", "852,000.00")
    row(330, "3", "Bon drills set - Medium", "6", "Set",
        "185,000.00" if with_prices_row3 else None,
        "1,110,000.00" if with_prices_row3 else None,
        notes="Please clarify spec")

    doc.save(path)
    doc.close()


def test_parse_alt_layout_quotation_pdf_extracts_meta_and_two_priced_rows(tmp_path):
    from app.services.parsing import parse_quotation

    pdf_path = tmp_path / "alt_quote.pdf"
    _build_alt_layout_quote_pdf(pdf_path, with_prices_row3=False)

    result = parse_quotation(pdf_path)

    assert result.quotation_ref == "TEST-QUO-2026-001"
    assert result.currency == "BTN"
    assert result.quotation_date and "2026" in result.quotation_date
    assert result.supplier_name_raw and "Demo Supplier" in result.supplier_name_raw

    # Three rows — two priced, one unpriced. "no_items_extracted" must NOT fire.
    assert "no_items_extracted" not in result.doc_warnings
    assert "missing_quotation_ref" not in result.doc_warnings
    assert "missing_currency" not in result.doc_warnings
    assert len(result.items) == 3

    r1, r2, r3 = result.items
    assert r1.description and "Bon drills set - Large" in r1.description
    assert r1.quantity == Decimal("6")
    assert r1.unit == "Set"
    assert r1.unit_price == Decimal("185000.00")
    assert r1.line_total == Decimal("1110000.0000")
    assert r1.currency == "BTN"

    assert r2.quantity == Decimal("6")
    assert r2.unit_price == Decimal("142000.00")
    assert r2.line_total == Decimal("852000.0000")

    # Row 3 is intentionally unpriced — kept with a missing_price warning.
    assert r3.unit_price is None
    assert r3.line_total is None
    assert r3.warnings is not None and "missing_price" in r3.warnings


def test_parse_alt_layout_quotation_handles_uppercase_ref(tmp_path):
    """Case-insensitive ref/currency labels still populate meta."""
    from app.services.parsing import parse_quotation

    pdf_path = tmp_path / "alt_quote_upper.pdf"
    _build_alt_layout_quote_pdf(
        pdf_path,
        with_prices_row3=True,
        ref_label="QUOTATION REF:",
    )
    result = parse_quotation(pdf_path)
    assert result.quotation_ref == "TEST-QUO-2026-001"
    assert result.currency == "BTN"


def test_parse_alt_layout_currency_from_price_header_when_label_omitted(tmp_path):
    """No 'Currency:' line → fall back to the ISO tag inside the price header."""
    from app.services.parsing import parse_quotation

    pdf_path = tmp_path / "alt_quote_no_currency_label.pdf"
    _build_alt_layout_quote_pdf(
        pdf_path,
        with_prices_row3=False,
        currency_label=None,
    )
    result = parse_quotation(pdf_path)
    assert result.currency == "BTN"  # from "Unit Price (BTN)"


def test_parse_quotation_synthetic_fallback_still_parses_15_rows():
    """Regression guard: header detection must stay compatible with the
    existing synthetic ``quotation_volteq.pdf`` (15 priced rows, INR, 18% GST).
    """
    from app.services.parsing import parse_quotation

    synthetic = DATASET_PDF_DIR / "quotation_volteq.pdf"
    result = parse_quotation(synthetic)
    assert result.quotation_ref == "VOLTEQ-Q-2026-087"
    assert result.currency == "INR"
    assert result.tax_pct == Decimal("18")
    assert len(result.items) == 15
    assert result.items[0].unit_price == Decimal("12500")
    assert result.items[0].discount_pct == Decimal("5")
    assert result.items[0].lead_time_weeks == 4
    assert result.items[0].warranty_months == 24
