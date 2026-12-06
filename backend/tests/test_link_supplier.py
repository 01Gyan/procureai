"""POST /documents/{id}/supplier — reviewer-explicit supplier linking.

Covers:
  - happy path on a parsed quotation: every QuoteItem gets supplier_id;
    GET /projects/{id}/quote-items returns supplier_name.
  - unknown supplier_id → 400 ``unknown_supplier`` (no supplier created).
  - missing supplier_id in the body → 422 (Pydantic).
  - non-quotation document (BOQ) → 400 ``not_a_quotation_document``.
  - unknown document id → 404.
  - document with no parsed quote items → 409 ``no_quote_items_to_link``.
  - re-linking the same document to a different supplier updates in place.
  - linking one quotation does not touch quote items of another quotation
    in the same project.
  - linking does not create duplicate supplier rows.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import func, select

from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier

DATASET_PDF_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source" / "pdf"
)


# ---- Helpers ---------------------------------------------------------------


def _create_project(v2_buyer_client, name: str) -> dict:
    r = v2_buyer_client.post("/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _upload_extract_parse(
    client, v2_buyer_client, project_id: str, filename: str, doc_type: str,
) -> dict:
    pdf_bytes = (DATASET_PDF_DIR / filename).read_bytes()
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc = up.json()
    ex = v2_buyer_client.post(f"/documents/{doc['id']}/extract")
    assert ex.status_code == 200 and ex.json()["parse_status"] == "parsed"
    pi = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert pi.status_code == 200, pi.text
    return doc


def _create_supplier(v2_buyer_client, name: str) -> dict:
    r = v2_buyer_client.post("/suppliers", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


# ---- Happy path + supplier_name display ------------------------------------


def test_link_supplier_valid_sets_supplier_id_on_every_quote_item(
    client, v2_buyer_client, db_session,
):
    """A valid link stamps supplier_id onto every QuoteItem belonging to the
    document and surfaces supplier_name through GET /quote-items."""
    proj = _create_project(v2_buyer_client,"Link happy path")
    doc = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    sup = _create_supplier(v2_buyer_client,"Target Supplier Ltd")

    quote_rows_before = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc["id"]))
    ).all()
    assert len(quote_rows_before) > 0

    resp = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup["id"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["document_id"] == doc["id"]
    assert body["supplier_id"] == sup["id"]
    assert body["supplier_name"] == "Target Supplier Ltd"
    assert body["quote_items_updated"] == len(quote_rows_before)

    db_session.expire_all()
    after = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc["id"]))
    ).all()
    assert all(str(q.supplier_id) == sup["id"] for q in after)

    # Downstream display: supplier_name is joined in by /quote-items.
    listing = v2_buyer_client.get(f"/projects/{proj['id']}/quote-items")
    assert listing.status_code == 200
    names = {row["supplier_name"] for row in listing.json()}
    assert names == {"Target Supplier Ltd"}


# ---- Validation branches ---------------------------------------------------


def test_link_supplier_rejects_unknown_supplier_id_with_400(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client,"Link unknown supplier")
    doc = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    suppliers_before = db_session.scalar(select(func.count(Supplier.id)))
    # Pre-state: whatever parse-items auto-matched (or didn't) must stay that way.
    supplier_ids_before = {
        (q.id, q.supplier_id) for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc["id"]))
        ).all()
    }
    assert supplier_ids_before, "fixture should have quote items"

    resp = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "unknown_supplier"

    # No supplier row was created as a side effect.
    db_session.expire_all()
    suppliers_after = db_session.scalar(select(func.count(Supplier.id)))
    assert suppliers_after == suppliers_before

    # Quote items' supplier_id is unchanged from the pre-request snapshot:
    # a rejected link must never silently alter stored data.
    supplier_ids_after = {
        (q.id, q.supplier_id) for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc["id"]))
        ).all()
    }
    assert supplier_ids_after == supplier_ids_before


def test_link_supplier_missing_supplier_id_returns_422(client, v2_buyer_client):
    """Pydantic validation catches the empty body before it hits the handler."""
    proj = _create_project(v2_buyer_client,"Link missing supplier id")
    doc = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    resp = v2_buyer_client.post(f"/documents/{doc['id']}/supplier", json={})
    assert resp.status_code == 422, resp.text


def test_link_supplier_on_non_quotation_document_returns_400(client, v2_buyer_client):
    proj = _create_project(v2_buyer_client,"Link against BOQ")
    boq_doc = _upload_extract_parse(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")
    sup = _create_supplier(v2_buyer_client,"Any Vendor")
    resp = v2_buyer_client.post(
        f"/documents/{boq_doc['id']}/supplier",
        json={"supplier_id": sup["id"]},
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "not_a_quotation_document"
    assert detail["document_type"] == "boq"


def test_link_supplier_unknown_document_returns_404(client, v2_buyer_client):
    _create_supplier(v2_buyer_client,"Lonely Vendor")  # ensure there is a supplier
    sup_list = v2_buyer_client.get("/suppliers")
    sup_id = sup_list.json()[0]["id"] if sup_list.status_code == 200 else None
    resp = v2_buyer_client.post(
        f"/documents/{uuid.uuid4()}/supplier",
        json={"supplier_id": sup_id or str(uuid.uuid4())},
    )
    assert resp.status_code == 404


def test_link_supplier_with_no_parsed_quote_items_returns_409(client, v2_buyer_client, db_session):
    """Upload + extract but SKIP parse-items → 0 quote rows → 409."""
    proj = _create_project(v2_buyer_client,"Link before parse-items")
    sup = _create_supplier(v2_buyer_client,"Impatient Vendor")
    pdf_bytes = (DATASET_PDF_DIR / "quotation_volteq.pdf").read_bytes()
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": proj["id"], "type": "quotation"},
        files={"file": ("quotation_volteq.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    doc = up.json()
    # Deliberately skip /extract and /parse-items — zero quote rows.

    resp = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup["id"]},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "no_quote_items_to_link"


# ---- Isolation + duplicate-avoidance + re-link -----------------------------


def test_link_supplier_does_not_touch_other_quotation_in_same_project(
    client, v2_buyer_client, db_session,
):
    """Two quotations under one project; linking the second must leave the
    first's supplier_id state untouched."""
    proj = _create_project(v2_buyer_client,"Link isolation")
    doc_a = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    doc_b = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_northstar.pdf", "quotation",
    )
    sup_b = _create_supplier(v2_buyer_client,"Only Linked Vendor")

    # Pre-state: both docs have at least one quote item.
    before_a_ids = {
        q.id for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_a["id"]))
        ).all()
    }
    before_b_ids = {
        q.id for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_b["id"]))
        ).all()
    }
    assert before_a_ids and before_b_ids and before_a_ids.isdisjoint(before_b_ids)

    # Snapshot doc_a's supplier_id values (may be None or something the
    # parse-items auto-matcher assigned — either way they must not change).
    before_a_supplier_ids = {
        (q.id, q.supplier_id) for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_a["id"]))
        ).all()
    }

    resp = v2_buyer_client.post(
        f"/documents/{doc_b['id']}/supplier",
        json={"supplier_id": sup_b["id"]},
    )
    assert resp.status_code == 200
    db_session.expire_all()

    # doc_a unchanged.
    after_a_supplier_ids = {
        (q.id, q.supplier_id) for q in db_session.scalars(
            select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_a["id"]))
        ).all()
    }
    assert after_a_supplier_ids == before_a_supplier_ids

    # doc_b now points at sup_b for every row.
    after_b = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc_b["id"]))
    ).all()
    assert all(str(q.supplier_id) == sup_b["id"] for q in after_b)


def test_link_supplier_does_not_create_duplicate_supplier_rows(
    client, v2_buyer_client, db_session,
):
    proj = _create_project(v2_buyer_client,"No dup supplier")
    doc = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    sup = _create_supplier(v2_buyer_client,"Sole Supplier")

    suppliers_before = db_session.scalar(select(func.count(Supplier.id)))
    resp = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup["id"]},
    )
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    suppliers_after = db_session.scalar(select(func.count(Supplier.id)))
    assert suppliers_after == suppliers_before


def test_link_supplier_is_idempotent_and_supports_re_linking(client, v2_buyer_client, db_session):
    proj = _create_project(v2_buyer_client,"Idempotent + re-link")
    doc = _upload_extract_parse(
        client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation",
    )
    sup_a = _create_supplier(v2_buyer_client,"First Vendor")
    sup_b = _create_supplier(v2_buyer_client,"Second Vendor")

    # First link.
    r1 = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup_a["id"]},
    )
    assert r1.status_code == 200
    first_count = r1.json()["quote_items_updated"]
    assert first_count > 0

    # Second link to the SAME supplier — idempotent, same row count affected.
    r2 = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup_a["id"]},
    )
    assert r2.status_code == 200
    assert r2.json()["quote_items_updated"] == first_count

    # Third link redirects to a different supplier.
    r3 = v2_buyer_client.post(
        f"/documents/{doc['id']}/supplier",
        json={"supplier_id": sup_b["id"]},
    )
    assert r3.status_code == 200
    assert r3.json()["supplier_name"] == "Second Vendor"
    db_session.expire_all()
    rows = db_session.scalars(
        select(QuoteItem).where(QuoteItem.source_document_id == uuid.UUID(doc["id"]))
    ).all()
    assert all(str(q.supplier_id) == sup_b["id"] for q in rows)
