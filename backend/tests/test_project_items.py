"""Tests for GET /projects/{id}/boq-items and /quote-items.

Data is inserted directly via the ORM against the test SAVEPOINT session so
we don't depend on the PDF parser pipeline. Mirrors the test_task8_integration
pattern.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


def _mk_project(db, name: str = "Items test", org_id=None) -> Project:
    p = Project(name=name, status="draft", organization_id=org_id)
    db.add(p)
    db.flush()
    return p


def _mk_doc(db, project: Project, doc_type: str, filename: str) -> Document:
    d = Document(
        project_id=project.id, type=doc_type, filename=filename,
        storage_ref="/dev/null", parse_status="parsed",
    )
    db.add(d)
    db.flush()
    return d


# ---- /boq-items --------------------------------------------------------------


def test_list_boq_items_returns_project_scoped_rows_ordered_by_line_no(v2_buyer_client, db_session):
    p = _mk_project(db_session, "BOQ scope", org_id=v2_buyer_client.buyer_org_id)
    other = _mk_project(db_session, "BOQ scope other", org_id=v2_buyer_client.buyer_org_id)
    d = _mk_doc(db_session, p, "boq", "boq.pdf")
    d_other = _mk_doc(db_session, other, "boq", "boq_other.pdf")
    db_session.add(BoqItem(
        project_id=p.id, source_document_id=d.id, line_no=2,
        item_code="BOQ-002", description="Cable",
        quantity=Decimal("50"), unit="m",
    ))
    db_session.add(BoqItem(
        project_id=p.id, source_document_id=d.id, line_no=1,
        item_code="BOQ-001", description="MCCB 100A",
        quantity=Decimal("10"), unit="pcs",
    ))
    # Item in another project — must be filtered out.
    db_session.add(BoqItem(
        project_id=other.id, source_document_id=d_other.id, line_no=1,
        item_code="OTHER-001", description="Noise", quantity=Decimal("1"), unit="pcs",
    ))
    db_session.flush()

    r = v2_buyer_client.get(f"/projects/{p.id}/boq-items")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [row["item_code"] for row in body] == ["BOQ-001", "BOQ-002"]
    assert body[0]["description"] == "MCCB 100A"
    # Numeric(14,4) round-trips as a string with four decimals.
    assert body[0]["quantity"] == "10.0000"


def test_list_boq_items_empty_project(v2_buyer_client, db_session):
    p = _mk_project(db_session, "BOQ empty", org_id=v2_buyer_client.buyer_org_id)
    db_session.flush()
    r = v2_buyer_client.get(f"/projects/{p.id}/boq-items")
    assert r.status_code == 200
    assert r.json() == []


def test_list_boq_items_nonexistent_project_404(v2_buyer_client):
    r = v2_buyer_client.get("/projects/00000000-0000-0000-0000-000000000000/boq-items")
    assert r.status_code == 404


# ---- /quote-items ------------------------------------------------------------


def test_list_quote_items_includes_supplier_name_when_linked(v2_buyer_client, db_session):
    p = _mk_project(db_session, "QI supplier", org_id=v2_buyer_client.buyer_org_id)
    d = _mk_doc(db_session, p, "quotation", "q.pdf")
    s = Supplier(name="Volteq Pvt Ltd")
    db_session.add(s)
    db_session.flush()
    db_session.add(QuoteItem(
        project_id=p.id, source_document_id=d.id, supplier_id=s.id, line_no=1,
        description="MCCB 100A", quantity=Decimal("10"), unit="pcs",
        unit_price=Decimal("120.00"), currency="USD",
        line_total=Decimal("1200.00"),
    ))
    # Another item without supplier — supplier_name must be null.
    db_session.add(QuoteItem(
        project_id=p.id, source_document_id=d.id, supplier_id=None, line_no=2,
        description="Unknown line", quantity=Decimal("1"), unit="pcs",
        unit_price=None, currency=None,
    ))
    db_session.flush()

    r = v2_buyer_client.get(f"/projects/{p.id}/quote-items")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body) == 2
    first = body[0]
    assert first["description"] == "MCCB 100A"
    assert first["supplier_name"] == "Volteq Pvt Ltd"
    assert first["currency"] == "USD"
    assert first["unit_price"] == "120.0000"
    second = body[1]
    assert second["supplier_id"] is None
    assert second["supplier_name"] is None


def test_list_quote_items_empty_project(v2_buyer_client, db_session):
    p = _mk_project(db_session, "QI empty", org_id=v2_buyer_client.buyer_org_id)
    db_session.flush()
    r = v2_buyer_client.get(f"/projects/{p.id}/quote-items")
    assert r.status_code == 200
    assert r.json() == []


def test_list_quote_items_nonexistent_project_404(v2_buyer_client):
    r = v2_buyer_client.get("/projects/00000000-0000-0000-0000-000000000000/quote-items")
    assert r.status_code == 404
