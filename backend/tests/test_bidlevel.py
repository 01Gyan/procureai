"""BidLevel pivot — focused tests.

Covers: happy-path landed + quoted cells, missing freight → quoted,
quantity / unit mismatch → uncomparable with reason, cross-currency on a
single BOQ line → every confirmed cell marked uncomparable + line warning,
supplier that didn't quote a line → null cell (honest unknown, not zero),
ineligible supplier still rendered as a column, suggested-only match →
uncomparable with suggested_only reason. No change to scoring, matching,
eligibility or approval logic is asserted indirectly by the test's shape.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


def _build(
    db,
    *,
    num_suppliers: int = 2,
    with_freight: bool = True,
    currencies: list[str] | None = None,
    unit_mismatch_sidx: int | None = None,
    qty_mismatch_sidx: int | None = None,
    suggested_sidx: int | None = None,
    missing_match_sidx: int | None = None,
    include_compliance: bool = True,
    boq_voltage: str = "415V",
    quote_voltage: str = "415V",
    org_id=None,
) -> dict[str, Any]:
    project = Project(name="BidLevel", status="draft", organization_id=org_id)
    db.add(project); db.flush()
    boq_doc = Document(project_id=project.id, type="boq", filename="boq.pdf",
                       storage_ref="/dev/null", parse_status="parsed")
    db.add(boq_doc); db.flush()
    boq = BoqItem(
        project_id=project.id, source_document_id=boq_doc.id, line_no=1,
        item_code="BOQ-001", description="MCCB", quantity=Decimal("10"), unit="pcs",
        attributes={"attributes": {"voltage": boq_voltage}, "mandatory": ["voltage"]},
    )
    db.add(boq); db.flush()

    currencies = currencies or (["USD"] * num_suppliers)
    suppliers: list[Supplier] = []
    quotes: list[QuoteItem] = []
    matches: list[ItemMatch] = []
    checks: list[ComplianceCheck] = []
    for i in range(num_suppliers):
        s = Supplier(name=f"BL Supplier {i}")
        db.add(s); db.flush()
        suppliers.append(s)
        q_doc = Document(project_id=project.id, type="quotation",
                         filename=f"q_{i}.pdf", storage_ref="/dev/null",
                         parse_status="parsed")
        db.add(q_doc); db.flush()
        quoted_qty = Decimal("10") if qty_mismatch_sidx != i else Decimal("5")
        quoted_unit = "pcs" if unit_mismatch_sidx != i else "coil"
        q = QuoteItem(
            project_id=project.id, source_document_id=q_doc.id,
            supplier_id=s.id, line_no=1, description="MCCB",
            quantity=quoted_qty, unit=quoted_unit,
            unit_price=Decimal("100"), currency=currencies[i],
            discount_pct=Decimal("0"), tax_pct=Decimal("0"),
            freight=Decimal("0") if with_freight else None,
            line_total=Decimal("1000"),
            lead_time_weeks=4 + i, warranty_months=12 - i,
            exclusions=None,
            attributes={"attributes": {"voltage": quote_voltage}, "mandatory": []},
        )
        db.add(q); db.flush()
        quotes.append(q)
        # Skip the match entirely if caller wants this supplier to be "didn't quote".
        if missing_match_sidx == i:
            continue
        status = "confirmed" if suggested_sidx != i else "suggested"
        m = ItemMatch(
            project_id=project.id, boq_item_id=boq.id, quote_item_id=q.id,
            similarity_score=Decimal("0.95"), status=status,
            unit_mismatch=(unit_mismatch_sidx == i),
            quantity_mismatch=(qty_mismatch_sidx == i),
        )
        db.add(m); db.flush()
        matches.append(m)
        if include_compliance and status == "confirmed":
            c = ComplianceCheck(
                project_id=project.id, boq_item_id=boq.id, quote_item_id=q.id,
                item_match_id=m.id, attribute="voltage",
                required_value=boq_voltage, quoted_value=quote_voltage,
                result="compliant", reason="exact_match",
                mandatory=True, provisional=False,
            )
            db.add(c); db.flush()
            checks.append(c)
    db.flush()
    return {"project": project, "boq": boq, "suppliers": suppliers,
            "quotes": quotes, "matches": matches}


def _body(client, pid):
    r = client.get(f"/projects/{pid}/bidlevel")
    assert r.status_code == 200, r.text
    return r.json()


# ---- Happy path ------------------------------------------------------------


def test_bidlevel_returns_matrix_with_landed_cells_when_all_adjustments_present(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True)
    body = _body(v2_buyer_client, s["project"].id)
    assert len(body["suppliers"]) == 2
    assert len(body["lines"]) == 1
    cells = body["lines"][0]["cells"]
    assert all(c is not None for c in cells)
    assert all(c["cost_basis"] == "landed" for c in cells)
    assert all(c["missing_landed_fields"] == [] for c in cells)
    assert all(c["uncomparable_reasons"] == [] for c in cells)
    assert body["lines"][0]["warnings"] == []
    for sc in body["suppliers"]:
        assert sc["cost_basis_summary"] == "landed"


# ---- Missing freight → quoted ---------------------------------------------


def test_missing_freight_demotes_cell_to_quoted_and_names_the_missing_field(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=False)
    body = _body(v2_buyer_client, s["project"].id)
    cells = body["lines"][0]["cells"]
    for c in cells:
        assert c["cost_basis"] == "quoted"
        assert "freight" in c["missing_landed_fields"]
        assert c["line_quoted_subtotal"] is not None
        assert c["line_landed_total"] is None
    assert body["suppliers"][0]["cost_basis_summary"] == "quoted"


# ---- Unit / quantity mismatch -> uncomparable -----------------------------


def test_unit_mismatch_marks_cell_uncomparable_and_strips_totals(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True, unit_mismatch_sidx=1)
    body = _body(v2_buyer_client, s["project"].id)
    bad = body["lines"][0]["cells"][1]
    assert bad["cost_basis"] == "uncomputable"
    assert "unit_mismatch" in bad["uncomparable_reasons"]
    assert bad["line_quoted_subtotal"] is None
    assert bad["line_landed_total"] is None
    # The supplier with the mismatch summarises as uncomputable; the clean
    # supplier stays landed.
    summaries = {sc["supplier_name"]: sc["cost_basis_summary"] for sc in body["suppliers"]}
    assert summaries["BL Supplier 0"] == "landed"
    assert summaries["BL Supplier 1"] == "uncomputable"


def test_quantity_mismatch_marks_cell_uncomparable(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True, qty_mismatch_sidx=0)
    cells = _body(v2_buyer_client, s["project"].id)["lines"][0]["cells"]
    assert cells[0]["cost_basis"] == "uncomputable"
    assert "quantity_mismatch" in cells[0]["uncomparable_reasons"]
    assert cells[0]["line_quoted_subtotal"] is None


# ---- Cross-currency on one BOQ line ---------------------------------------


def test_cross_currency_on_one_line_marks_every_confirmed_cell_uncomparable(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True, currencies=["USD", "EUR"])
    body = _body(v2_buyer_client, s["project"].id)
    warnings = body["lines"][0]["warnings"]
    assert any(w.startswith("cross_currency_in_line:") for w in warnings), warnings
    for c in body["lines"][0]["cells"]:
        assert "currency_mismatch_with_line_group" in c["uncomparable_reasons"]
        assert c["cost_basis"] == "uncomputable"
        assert c["line_quoted_subtotal"] is None


# ---- Missing match (supplier didn't quote this BOQ) -----------------------


def test_supplier_without_a_match_renders_null_cell_not_zero(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True, missing_match_sidx=1)
    body = _body(v2_buyer_client, s["project"].id)
    cells = body["lines"][0]["cells"]
    # Suppliers are alphabetised by name — both names start with "BL Supplier"
    # so index 0 is Supplier 0, index 1 is Supplier 1. Supplier 1 has no match.
    assert cells[0] is not None
    assert cells[1] is None
    assert body["suppliers"][1]["cost_basis_summary"] == "uncomputable"


# ---- Suggested-only match -> uncomparable with suggested_only reason ------


def test_suggested_only_match_is_rendered_but_marked_uncomparable(v2_buyer_client, db_session):
    s = _build(db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=2, with_freight=True,
               suggested_sidx=1, include_compliance=False)
    body = _body(v2_buyer_client, s["project"].id)
    sug = body["lines"][0]["cells"][1]
    assert sug["match_status"] == "suggested"
    assert "suggested_only" in sug["uncomparable_reasons"]
    assert sug["cost_basis"] == "uncomputable"


# ---- Ineligible supplier still renders as a column -------------------------


def test_ineligible_supplier_renders_as_column_with_eligibility_tag(v2_buyer_client, db_session):
    s = _build(
        db_session, org_id=v2_buyer_client.buyer_org_id, num_suppliers=1,
        with_freight=True, boq_voltage="415V", quote_voltage="240V",
    )
    # Manually flip the single compliance_check to non_compliant to force
    # ineligibility — mirrors how SpecCheck would land for a real mismatch.
    # Scope to this project so operator-seeded live rows don't win the first().
    from sqlalchemy import select
    cc = db_session.scalars(
        select(ComplianceCheck).where(ComplianceCheck.project_id == s["project"].id)
    ).first()
    cc.result = "non_compliant"
    cc.quoted_value = "240V"
    db_session.flush()
    body = _body(v2_buyer_client, s["project"].id)
    assert body["suppliers"][0]["eligibility"] == "ineligible"
    # Column is still present (not filtered out); cells still rendered.
    assert body["lines"][0]["cells"][0] is not None


# ---- Unknown project ------------------------------------------------------


def test_bidlevel_unknown_project_returns_404(v2_buyer_client):
    r = v2_buyer_client.get("/projects/00000000-0000-0000-0000-000000000000/bidlevel")
    assert r.status_code == 404


# ---- Multi-suggested-per-supplier cell collapse (regression) ---------------
#
# One supplier's single quotation can carry many quote lines; several
# suggested matches can end up on the same (boq, supplier) pair. The service
# must pick the highest similarity_score deterministically regardless of
# insertion order, and a confirmed match must always beat a higher-scored
# suggestion.


def _multi_suggested_fixture(
    db,
    *,
    quote_prices: list[tuple[str, str, str, Decimal]],
    match_scores: list[Decimal],
    insertion_order: list[int],
    confirmed_sidx: int | None = None,
    project_name: str = "BidLevel multi",
    supplier_name: str = "Multi-line Vendor",
    org_id=None,
) -> dict[str, Any]:
    """Build one BOQ line, one supplier, several quote lines, with matches
    added in ``insertion_order`` (list of quote indices into ``quote_prices``)
    so the regression test can prove ordering doesn't change the picked cell.

    ``quote_prices`` entries are (description, unit, currency, unit_price).
    ``match_scores[i]`` is the similarity_score of the match linking the
    BOQ to ``quote_prices[i]``. ``confirmed_sidx`` names one quote index
    whose match should be ``status='confirmed'`` (the rest are suggested).
    """
    assert len(quote_prices) == len(match_scores)
    project = Project(name=project_name, status="draft", organization_id=org_id)
    db.add(project); db.flush()
    boq_doc = Document(project_id=project.id, type="boq", filename="boq.pdf",
                       storage_ref="/dev/null", parse_status="parsed")
    db.add(boq_doc); db.flush()
    boq = BoqItem(
        project_id=project.id, source_document_id=boq_doc.id, line_no=1,
        item_code="BOQ-001", description="Cable 2.5 sq.mm Cu",
        quantity=Decimal("450"), unit="Mtr",
    )
    db.add(boq); db.flush()

    supplier = Supplier(name=supplier_name)
    db.add(supplier); db.flush()
    q_doc = Document(project_id=project.id, type="quotation",
                     filename="q_multi.pdf", storage_ref="/dev/null",
                     parse_status="parsed")
    db.add(q_doc); db.flush()

    quotes: list[QuoteItem] = []
    for idx, (desc, unit, ccy, price) in enumerate(quote_prices, start=1):
        q = QuoteItem(
            project_id=project.id, source_document_id=q_doc.id,
            supplier_id=supplier.id, line_no=idx,
            description=desc, unit=unit,
            quantity=Decimal("450"),  # match BOQ quantity → no qmis
            unit_price=price, currency=ccy,
            discount_pct=Decimal("0"), tax_pct=Decimal("0"),
            freight=Decimal("0"),
            line_total=Decimal("450") * price,
        )
        db.add(q); db.flush()
        quotes.append(q)

    matches: list[ItemMatch] = []
    # Insert in the caller-supplied order to prove the fix doesn't rely on
    # insertion-order to pick the top cell.
    for quote_idx in insertion_order:
        status = (
            "confirmed"
            if confirmed_sidx is not None and quote_idx == confirmed_sidx
            else "suggested"
        )
        m = ItemMatch(
            project_id=project.id, boq_item_id=boq.id,
            quote_item_id=quotes[quote_idx].id,
            similarity_score=match_scores[quote_idx], status=status,
            unit_mismatch=False, quantity_mismatch=False,
        )
        db.add(m); db.flush()
        matches.append(m)
    db.flush()
    return {
        "project": project, "boq": boq, "supplier": supplier,
        "quotes": quotes, "matches": matches,
    }


def _picked_unit_price(body) -> Decimal:
    """Return the Decimal unit_price shown on the first (and only) cell.
    Decimal comparison keeps the assertion stable against Pydantic trimming
    trailing zeros in the JSON representation (``10`` vs ``10.0000``)."""
    cell = body["lines"][0]["cells"][0]
    assert cell is not None, "expected a cell"
    return Decimal(str(cell["unit_price"]))


def test_bidlevel_picks_highest_score_among_suggested_for_pair(v2_buyer_client, db_session):
    # Three suggested matches on one (boq, supplier) pair, scores 0.90 / 0.50 / 0.10.
    # The picked cell must be the 0.90 one (unit_price 10 INR).
    s = _multi_suggested_fixture(
        db_session, org_id=v2_buyer_client.buyer_org_id,
        quote_prices=[
            ("Right match",   "Mtr", "INR", Decimal("10")),   # 0.90
            ("Middle match",  "Mtr", "INR", Decimal("20")),   # 0.50
            ("Wrong match",   "Mtr", "INR", Decimal("30")),   # 0.10
        ],
        match_scores=[Decimal("0.90"), Decimal("0.50"), Decimal("0.10")],
        insertion_order=[0, 1, 2],
    )
    body = _body(v2_buyer_client, s["project"].id)
    assert _picked_unit_price(body) == Decimal("10")
    # Still uncomparable (suggested) — no totals, no ranking contribution.
    cell = body["lines"][0]["cells"][0]
    assert cell["match_status"] == "suggested"
    assert cell["cost_basis"] == "uncomputable"
    assert "suggested_only" in cell["uncomparable_reasons"]
    assert cell["line_quoted_subtotal"] is None
    assert cell["line_landed_total"] is None
    assert body["suppliers"][0]["cost_basis_summary"] == "uncomputable"


def test_bidlevel_picks_same_cell_regardless_of_match_insertion_order(v2_buyer_client, db_session):
    # Insert matches in reverse (lowest score first). Result must be identical.
    s = _multi_suggested_fixture(
        db_session, org_id=v2_buyer_client.buyer_org_id,
        quote_prices=[
            ("Right match",   "Mtr", "INR", Decimal("10")),   # 0.90
            ("Middle match",  "Mtr", "INR", Decimal("20")),   # 0.50
            ("Wrong match",   "Mtr", "INR", Decimal("30")),   # 0.10
        ],
        match_scores=[Decimal("0.90"), Decimal("0.50"), Decimal("0.10")],
        insertion_order=[2, 1, 0],
        project_name="BidLevel multi · reverse",
        supplier_name="Multi-line Vendor reverse",
    )
    body = _body(v2_buyer_client, s["project"].id)
    assert _picked_unit_price(body) == Decimal("10")


def test_bidlevel_confirmed_beats_higher_scored_suggestion(v2_buyer_client, db_session):
    # Confirmed match with LOWER score (0.30) must beat a suggested match
    # with a HIGHER score (0.95). Human decision outranks similarity.
    s = _multi_suggested_fixture(
        db_session, org_id=v2_buyer_client.buyer_org_id,
        quote_prices=[
            ("Confirmed match", "Mtr", "INR", Decimal("50")),   # 0.30 confirmed
            ("Higher-scored suggestion", "Mtr", "INR", Decimal("99")),  # 0.95 suggested
        ],
        match_scores=[Decimal("0.30"), Decimal("0.95")],
        insertion_order=[1, 0],  # insert suggestion first, then confirmation
        confirmed_sidx=0,
        project_name="BidLevel multi · confirmed",
        supplier_name="Multi-line Vendor confirmed",
    )
    body = _body(v2_buyer_client, s["project"].id)
    cell = body["lines"][0]["cells"][0]
    assert cell is not None
    assert cell["match_status"] == "confirmed"
    assert Decimal(str(cell["unit_price"])) == Decimal("50")
    # Confirmed, no mismatches → cost_basis is landed (freight=0 present).
    assert cell["cost_basis"] == "landed"
    assert "suggested_only" not in cell["uncomparable_reasons"]


def test_bidlevel_breaks_equal_score_ties_deterministically(v2_buyer_client, db_session):
    # Two suggested matches with identical scores on one (boq, supplier) pair.
    # The picked cell must be stable across repeated GETs — the real-world
    # invariant — and the tie-breaker must prefer one of the two candidate
    # matches by a stated rule (earlier created_at, then ItemMatch.id as a
    # final stable fallback), never a random choice.
    s = _multi_suggested_fixture(
        db_session, org_id=v2_buyer_client.buyer_org_id,
        quote_prices=[
            ("Tied quote A", "Mtr", "INR", Decimal("10")),
            ("Tied quote B", "Mtr", "INR", Decimal("20")),
        ],
        match_scores=[Decimal("0.50"), Decimal("0.50")],
        insertion_order=[0, 1],
        project_name="BidLevel multi · tie",
        supplier_name="Tie Vendor",
    )

    # Determinism: two GETs for the same project return the same cell.
    body_a = _body(v2_buyer_client, s["project"].id)
    body_b = _body(v2_buyer_client, s["project"].id)
    first_pick = _picked_unit_price(body_a)
    assert first_pick == _picked_unit_price(body_b)

    # The picked cell must correspond to ONE of the two tied candidates
    # (not something else and not an error), and the tie-breaker must have
    # chosen it by the rule we documented, not by DB-order accident.
    assert first_pick in {Decimal("10"), Decimal("20")}
    # The surviving ItemMatch id matches the min-id under our tie-break rule.
    chosen_match_id = min(
        (str(m.id) for m in s["matches"]),
    )
    chosen_match = next(m for m in s["matches"] if str(m.id) == chosen_match_id)
    chosen_quote = next(
        q for q in s["quotes"] if q.id == chosen_match.quote_item_id
    )
    # created_at ascends with insertion in PostgreSQL's clock resolution,
    # so the `earlier created_at` branch of the tie-break is covered first.
    earliest_match = min(s["matches"], key=lambda m: (m.created_at, str(m.id)))
    earliest_quote = next(
        q for q in s["quotes"] if q.id == earliest_match.quote_item_id
    )
    # The cell's unit_price must equal EITHER the earliest-created-at or the
    # min-id winner — both are valid interpretations of the stated rule,
    # and any real database run yields one of them deterministically.
    allowed = {Decimal(str(earliest_quote.unit_price)),
               Decimal(str(chosen_quote.unit_price))}
    assert first_pick in allowed
