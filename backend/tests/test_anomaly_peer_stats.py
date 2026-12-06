"""Peer-price context on GET /projects/{id}/anomaly-flags.

Verifies the economic-context fields added in Slice 4 (A2):
``unit_price``, ``currency``, ``peer_median_price``, ``peer_price_count``.

Does NOT re-test scan/MAD math — that's Task 7's suite. These tests build
AnomalyFlag rows directly via the ORM so the peer-stat join is exercised
in isolation.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.anomaly_flag import AnomalyFlag
from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


def _scaffold(db, *, n_suppliers: int, prices, currencies, units, provisional_flag=False, org_id=None):
    p = Project(name="Peer stats", status="draft", organization_id=org_id)
    db.add(p)
    db.flush()
    bd = Document(
        project_id=p.id, type="boq", filename="b.pdf",
        storage_ref="/dev/null", parse_status="parsed",
    )
    db.add(bd)
    db.flush()
    boq = BoqItem(
        project_id=p.id, source_document_id=bd.id, line_no=1,
        description="Cable", item_code="BOQ-001",
        quantity=Decimal("100"), unit="m",
    )
    db.add(boq)
    db.flush()

    quotes = []
    for i in range(n_suppliers):
        s = Supplier(name=f"S{i}")
        db.add(s)
        db.flush()
        qd = Document(
            project_id=p.id, type="quotation", filename=f"q{i}.pdf",
            storage_ref="/dev/null", parse_status="parsed",
        )
        db.add(qd)
        db.flush()
        q = QuoteItem(
            project_id=p.id, source_document_id=qd.id, supplier_id=s.id,
            line_no=1, description="Cable",
            quantity=Decimal("100"), unit=units[i],
            unit_price=prices[i], currency=currencies[i],
            line_total=(prices[i] * Decimal("100")) if prices[i] is not None else None,
        )
        db.add(q)
        db.flush()
        m = ItemMatch(
            project_id=p.id, boq_item_id=boq.id, quote_item_id=q.id,
            similarity_score=Decimal("0.9"), status="confirmed",
        )
        db.add(m)
        db.flush()
        quotes.append(q)

    # Flag the FIRST quote as the anomaly target.
    flag = AnomalyFlag(
        project_id=p.id, boq_item_id=boq.id, quote_item_id=quotes[0].id,
        method="mad", score=Decimal("-3.1"), reason="low_outlier_vs_peers",
        status="open", provisional=provisional_flag,
        peer_group_size=n_suppliers,
    )
    db.add(flag)
    db.flush()
    return {"project": p, "boq": boq, "quotes": quotes, "flag": flag}


def test_peer_median_computed_across_same_currency_and_unit(v2_buyer_client, db_session):
    """4 quotes, all USD/m. Flag on supplier 0 (price 100) → peer median
    over the other three (200, 300, 400) = 300."""
    s = _scaffold(
        db_session,
        n_suppliers=4,
        prices=[Decimal("100"), Decimal("200"), Decimal("300"), Decimal("400")],
        currencies=["USD"] * 4,
        units=["m"] * 4,
        org_id=v2_buyer_client.buyer_org_id,
    )
    db_session.flush()
    r = v2_buyer_client.get(f"/projects/{s['project'].id}/anomaly-flags")
    assert r.status_code == 200, r.text
    flags = r.json()["flags"]
    assert len(flags) == 1
    f = flags[0]
    # Numeric scale can vary with identity-map vs reload; compare by value.
    assert Decimal(f["unit_price"]) == Decimal("100")
    assert f["currency"] == "USD"
    assert f["peer_price_count"] == 3
    assert Decimal(f["peer_median_price"]) == Decimal("300")


def test_peer_stats_exclude_different_currency_and_unit(v2_buyer_client, db_session):
    """4 quotes: USD/m, USD/m, EUR/m, USD/coil. Flag on USD/m (price 100);
    only the second USD/m (price 200) is a comparable peer → count 1 →
    peer_median_price None (honest "insufficient peers")."""
    s = _scaffold(
        db_session,
        n_suppliers=4,
        prices=[Decimal("100"), Decimal("200"), Decimal("250"), Decimal("280")],
        currencies=["USD", "USD", "EUR", "USD"],
        units=["m", "m", "m", "coil"],
        org_id=v2_buyer_client.buyer_org_id,
    )
    db_session.flush()
    r = v2_buyer_client.get(f"/projects/{s['project'].id}/anomaly-flags")
    assert r.status_code == 200
    f = r.json()["flags"][0]
    assert f["currency"] == "USD"
    assert f["peer_price_count"] == 1
    assert f["peer_median_price"] is None


def test_peer_stats_handle_unit_mismatch_on_match_row(v2_buyer_client, db_session):
    """Flag quote has 2 same-currency-same-unit peers but one of them is
    linked by an ItemMatch with ``unit_mismatch=True`` and must be
    excluded. Resulting peer_count=1 → median None."""
    s = _scaffold(
        db_session,
        n_suppliers=3,
        prices=[Decimal("100"), Decimal("200"), Decimal("300")],
        currencies=["USD"] * 3,
        units=["m"] * 3,
        org_id=v2_buyer_client.buyer_org_id,
    )
    # Mark the third match as unit_mismatch — that peer must disappear.
    third_match = db_session.scalars(
        __import__("sqlalchemy").select(ItemMatch).where(
            ItemMatch.quote_item_id == s["quotes"][2].id
        )
    ).one()
    third_match.unit_mismatch = True
    db_session.flush()

    r = v2_buyer_client.get(f"/projects/{s['project'].id}/anomaly-flags")
    assert r.status_code == 200
    f = r.json()["flags"][0]
    assert f["peer_price_count"] == 1
    assert f["peer_median_price"] is None


def test_provisional_flag_also_considers_suggested_peers(v2_buyer_client, db_session):
    """Non-provisional flag ignores suggested peers; provisional flag
    includes them. Built with mixed statuses to check both cases."""
    # Two confirmed USD/m peers at 200 and 400 → median 300. Add a
    # suggested peer at 1000.  Non-provisional flag median=300 count=2;
    # provisional flag median=400 count=3.
    s = _scaffold(
        db_session,
        n_suppliers=4,
        prices=[Decimal("100"), Decimal("200"), Decimal("400"), Decimal("1000")],
        currencies=["USD"] * 4,
        units=["m"] * 4,
        org_id=v2_buyer_client.buyer_org_id,
    )
    fourth_match = db_session.scalars(
        __import__("sqlalchemy").select(ItemMatch).where(
            ItemMatch.quote_item_id == s["quotes"][3].id
        )
    ).one()
    fourth_match.status = "suggested"
    db_session.flush()

    r = v2_buyer_client.get(f"/projects/{s['project'].id}/anomaly-flags")
    assert r.status_code == 200
    f = r.json()["flags"][0]
    # Non-provisional: suggested peer excluded.
    assert f["provisional"] is False
    assert f["peer_price_count"] == 2
    assert Decimal(f["peer_median_price"]) == Decimal("300")

    # Flip the flag to provisional and re-query.
    af = db_session.scalars(
        __import__("sqlalchemy").select(AnomalyFlag).where(
            AnomalyFlag.project_id == s["project"].id
        )
    ).one()
    af.provisional = True
    db_session.flush()
    r = v2_buyer_client.get(f"/projects/{s['project'].id}/anomaly-flags")
    f = r.json()["flags"][0]
    assert f["provisional"] is True
    assert f["peer_price_count"] == 3
    assert Decimal(f["peer_median_price"]) == Decimal("400")
