"""Tests for POST /documents/{id}/extract — PDF text extraction via PyMuPDF.

Uses the synthetic PDFs under ``datasets/synthetic/electrical-v1/source/pdf/``
to verify that supplier names, item descriptions, outlier prices, exclusion
clauses and deliberate missing-spec notes are preserved through extraction.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pymupdf

from app.models.document import Document

DATASET_PDF_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source" / "pdf"
)


def _create_project(v2_buyer_client, name: str = "Extract test") -> dict:
    resp = v2_buyer_client.post("/projects", json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _upload_pdf(v2_buyer_client, project_id: str, filename: str, doc_type: str) -> str:
    pdf_bytes = (DATASET_PDF_DIR / filename).read_bytes()
    assert pdf_bytes, f"synthetic PDF {filename} is empty — dataset missing?"
    files = {"file": (filename, pdf_bytes, "application/pdf")}
    data = {"project_id": project_id, "type": doc_type}
    resp = v2_buyer_client.post("/documents", data=data, files=files)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _full_text(doc: Document) -> str:
    assert doc.extracted is not None
    return "\n".join(p["text"] for p in doc.extracted["pages"])


# ---- Happy paths against the synthetic PDFs -----------------------------------


def test_extract_volteq_quotation_preserves_supplier_price_and_exclusion(
    client, v2_buyer_client, db_session,
):
    proj = _create_project(v2_buyer_client, name="Volteq extract")
    doc_id = _upload_pdf(v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation")

    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parse_status"] == "parsed"
    assert body["extraction_error"] is None
    assert body["page_count"] >= 1
    assert body["chars_extracted"] > 1_000

    doc = db_session.get(Document, uuid.UUID(doc_id))
    assert doc is not None and doc.parse_status == "parsed"
    text = _full_text(doc)
    assert "Volteq Switchgear" in text
    assert "Molded Case Circuit Breaker" in text
    assert "450.00" in text                        # deliberate HIGH-price outlier (BOQ-006)
    assert "Glands, lugs" in text                  # scope exclusion
    assert "Fourth pole not supplied" in text      # deliberate 3P-vs-4P note (BOQ-002)

    # Each stored page carries a 1-based page_no — needed for later evidence links.
    assert all(isinstance(p["page_no"], int) and p["page_no"] >= 1 for p in doc.extracted["pages"])
    assert doc.extracted["extractor"].startswith("pymupdf-")
    assert "extracted_at" in doc.extracted


def test_extract_meridian_led_datasheet_preserves_missing_spec_note(
    client, v2_buyer_client, db_session,
):
    proj = _create_project(v2_buyer_client, name="LED datasheet extract")
    doc_id = _upload_pdf(
        v2_buyer_client, proj["id"],
        "datasheet_led_highbay_150w_meridian.pdf", "datasheet",
    )

    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    assert resp.json()["parse_status"] == "parsed"

    text = _full_text(db_session.get(Document, uuid.UUID(doc_id)))
    # The deliberate "IP rating not stated" block must survive extraction verbatim.
    assert "Ingress protection" in text
    assert "UNKNOWN" in text


def test_extract_meridian_capacitor_datasheet_preserves_deviation(
    client, v2_buyer_client, db_session,
):
    proj = _create_project(v2_buyer_client, name="Capacitor datasheet extract")
    doc_id = _upload_pdf(
        v2_buyer_client, proj["id"],
        "datasheet_capacitor_bank_100kvar_meridian.pdf", "datasheet",
    )

    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    assert resp.json()["parse_status"] == "parsed"

    text = _full_text(db_session.get(Document, uuid.UUID(doc_id)))
    assert "DEVIATION NOTE" in text
    assert "NOT supplied" in text


# ---- Failure paths — must mark the row 'failed', not crash ---------------------


def test_extract_document_not_found_returns_404(client, v2_buyer_client):
    resp = v2_buyer_client.post(f"/documents/{uuid.uuid4()}/extract")
    assert resp.status_code == 404


def test_extract_unsupported_extension_marks_failed(client, v2_buyer_client,db_session):
    proj = _create_project(v2_buyer_client, name="Unsupported ext")
    # Legacy .doc (OLE2) is in the storage allowlist but python-docx cannot
    # read it; extract must refuse with an explicit Save-As-DOCX reason so
    # the operator knows what to do.
    files = {"file": ("legacy.doc", b"\xd0\xcf\x11\xe0 fake ole2", "application/msword")}
    data = {"project_id": proj["id"], "type": "boq"}
    up = v2_buyer_client.post("/documents", data=data, files=files)
    assert up.status_code == 201

    doc_id = up.json()["id"]
    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parse_status"] == "failed"
    assert body["extraction_error"] == "legacy_doc_not_supported:save_as_docx"

    doc = db_session.get(Document, uuid.UUID(doc_id))
    assert doc.parse_status == "failed"
    assert doc.extracted and "error" in doc.extracted


def test_extract_corrupt_pdf_marks_failed(client, v2_buyer_client,db_session):
    proj = _create_project(v2_buyer_client, name="Corrupt PDF")
    files = {"file": ("fake.pdf", b"not a real PDF " * 50, "application/pdf")}
    data = {"project_id": proj["id"], "type": "quotation"}
    up = v2_buyer_client.post("/documents", data=data, files=files)
    assert up.status_code == 201

    doc_id = up.json()["id"]
    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parse_status"] == "failed"
    err = body["extraction_error"]
    assert err is not None
    # Any of these are acceptable outcomes for a non-PDF byte stream; the point
    # is the server returned 200 instead of crashing.
    assert err.startswith(("open_failed:", "page_read_failed:", "no_text_layer"))


# ---- Invariants ---------------------------------------------------------------


def test_extract_preserves_original_file_bytes(client, v2_buyer_client,db_session, storage_root):
    proj = _create_project(v2_buyer_client, name="Preserve bytes")
    doc_id = _upload_pdf(v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation")

    doc = db_session.get(Document, uuid.UUID(doc_id))
    on_disk_before = (storage_root / doc.storage_ref).read_bytes()

    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200
    assert resp.json()["parse_status"] == "parsed"

    on_disk_after = (storage_root / doc.storage_ref).read_bytes()
    assert on_disk_before == on_disk_after, "Extraction must not touch the original file."


# ---- Additional cases from the verification brief ----------------------------


def _make_empty_pdf_bytes() -> bytes:
    """A valid PDF with a single blank page (no text, no shapes).

    Note: PyMuPDF refuses to save a truly 0-page PDF ("cannot save with zero
    pages"), so a 1-page blank is the closest construct for the "empty
    content" scenario. The extractor's ``empty_pdf`` guard still protects
    against a hand-crafted 0-page file being opened from disk; this test
    exercises the sibling ``no_text_layer`` guard that catches the
    user-facing "there is nothing to extract" case.
    """
    doc = pymupdf.open()
    doc.new_page()  # one blank page — no text, no shapes
    buf = doc.tobytes()
    doc.close()
    return buf


def _make_image_only_pdf_bytes() -> bytes:
    """One-page PDF with a vector shape but no text layer."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(50, 50, 300, 200), fill=(0.6, 0.6, 0.6))
    buf = doc.tobytes()
    doc.close()
    return buf


def test_extract_blank_pdf_marks_failed(client, v2_buyer_client,db_session):
    """A PDF whose page(s) carry no text → graceful 'no_text_layer' failure."""
    proj = _create_project(v2_buyer_client, name="Blank PDF")
    files = {"file": ("blank.pdf", _make_empty_pdf_bytes(), "application/pdf")}
    data = {"project_id": proj["id"], "type": "quotation"}
    up = v2_buyer_client.post("/documents", data=data, files=files)
    assert up.status_code == 201, up.text

    doc_id = up.json()["id"]
    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parse_status"] == "failed"
    assert body["extraction_error"] in {"empty_pdf", "no_text_layer"}

    doc = db_session.get(Document, uuid.UUID(doc_id))
    assert doc.parse_status == "failed"
    assert doc.extracted and "error" in doc.extracted


def test_extract_image_only_pdf_marks_failed(client, v2_buyer_client,db_session):
    proj = _create_project(v2_buyer_client, name="Image-only PDF")
    files = {"file": ("image-only.pdf", _make_image_only_pdf_bytes(), "application/pdf")}
    data = {"project_id": proj["id"], "type": "datasheet"}
    up = v2_buyer_client.post("/documents", data=data, files=files)
    assert up.status_code == 201, up.text

    doc_id = up.json()["id"]
    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["parse_status"] == "failed"
    # Vector-only page has no text → no_text_layer is the expected reason.
    assert body["extraction_error"] == "no_text_layer"


def test_upload_is_pending_then_extract_transitions_to_parsed(client, v2_buyer_client,db_session):
    """Explicit pending → parsed transition check per the verification brief."""
    proj = _create_project(v2_buyer_client, name="Transition test")

    # 1. Upload — status must be pending.
    doc_id = _upload_pdf(v2_buyer_client, proj["id"], "quotation_meridian.pdf", "quotation")
    doc = db_session.get(Document, uuid.UUID(doc_id))
    assert doc.parse_status == "pending"
    assert doc.extracted is None

    # 2. Extract — status must become parsed.
    resp = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert resp.status_code == 200, resp.text
    assert resp.json()["parse_status"] == "parsed"

    db_session.refresh(doc)
    assert doc.parse_status == "parsed"
    assert doc.extracted is not None
    assert doc.extracted["page_count"] >= 1
    assert isinstance(doc.extracted["pages"], list) and len(doc.extracted["pages"]) >= 1
    # Each page carries a 1-based page_no — the "source reference" primitive.
    for p in doc.extracted["pages"]:
        assert isinstance(p["page_no"], int) and p["page_no"] >= 1
        assert isinstance(p["text"], str)
    # Original upload metadata is preserved — filename + storage_ref untouched.
    assert doc.filename == "quotation_meridian.pdf"
    assert doc.storage_ref.endswith(".pdf")
