"""Tests for BOQ ↔ Quotation item matching (TF-IDF + cosine).

Exercises the full route → service → DB path against the synthetic PDFs.
Covers happy cases, mismatch detection, status-not-auto-confirmed, missing
descriptions / empty projects / unknown projects, idempotency, confirm /
reject round-trips, and preservation of human decisions across re-runs.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem

DATASET_PDF_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source" / "pdf"
)


# ---- Helpers -----------------------------------------------------------------


def _create_project(client, name: str = "Matching test") -> dict:
    r = client.post("/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _upload_extract_parse(
    client, project_id: str, filename: str, doc_type: str,
) -> dict:
    pdf_bytes = (DATASET_PDF_DIR / filename).read_bytes()
    up = client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc = up.json()

    ex = client.post(f"/documents/{doc['id']}/extract")
    assert ex.status_code == 200 and ex.json()["parse_status"] == "parsed"

    pi = client.post(f"/documents/{doc['id']}/parse-items")
    assert pi.status_code == 200, pi.text
    return doc


def _prepare_full_project(client, project_name: str, quotation_filenames: list[str]) -> dict:
    """Project pre-loaded with BOQ + the given quotation PDFs."""
    proj = _create_project(client, name=project_name)
    _upload_extract_parse(client, proj["id"], "boq.pdf", "boq")
    for fname in quotation_filenames:
        _upload_extract_parse(client, proj["id"], fname, "quotation")
    return proj


# ---- Happy path --------------------------------------------------------------


def test_suggest_matches_links_equivalent_items(client, db_session):
    """BOQ-001 (MCCB 100A 4P 36kA) should match the three suppliers' L1 rows."""
    proj = _prepare_full_project(
        client, "Match happy",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )

    resp = client.post(
        f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "Similarity measures text overlap only" in body["disclaimer"]
    # 15 BOQ items × 3 top-k = 45 suggestions (if enough quote items exist)
    assert body["suggestions_created"] > 0
    assert body["confirmed_preserved"] == 0
    assert body["rejected_preserved"] == 0

    # Locate BOQ-001 and confirm its matches point at the expected quote lines.
    boq_001 = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(proj["id"]))
        .where(BoqItem.item_code == "BOQ-001")
    )
    assert boq_001 is not None

    matches_for_boq_001 = db_session.scalars(
        select(ItemMatch)
        .where(ItemMatch.boq_item_id == boq_001.id)
        .order_by(ItemMatch.similarity_score.desc())
    ).all()
    assert len(matches_for_boq_001) >= 1
    top = matches_for_boq_001[0]
    # Score invariants: in [0, 1], best match above a low floor.
    assert 0.0 <= float(top.similarity_score) <= 1.0
    assert float(top.similarity_score) > 0.1
    assert top.status == "suggested"
    # The description of the top match should be MCCB-related.
    top_quote = db_session.get(QuoteItem, top.quote_item_id)
    assert top_quote is not None
    top_desc = (top_quote.description or "").lower()
    assert "mccb" in top_desc or "circuit breaker" in top_desc


def test_all_scores_are_in_unit_interval(client, db_session):
    """Every stored similarity_score must satisfy 0.0 ≤ s ≤ 1.0."""
    proj = _prepare_full_project(client, "Score range", ["quotation_volteq.pdf"])
    resp = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3})
    assert resp.status_code == 200

    rows = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"]))
    ).all()
    assert len(rows) > 0
    for m in rows:
        s = float(m.similarity_score)
        assert 0.0 <= s <= 1.0, f"out-of-range score: {s}"
        band = m.confidence_band
        if s >= 0.6:
            assert band == "high"
        elif s >= 0.3:
            assert band == "medium"
        else:
            assert band == "low"


# ---- Mismatch detection ------------------------------------------------------


def test_unit_mismatch_is_flagged_for_coil_quotation(client, db_session):
    """BOQ-006 (metre) vs Northstar L6 (coil) — matcher must flag unit mismatch."""
    proj = _prepare_full_project(
        client, "Unit mismatch", ["quotation_northstar.pdf"],
    )
    resp = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    assert resp.status_code == 200

    boq_006 = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(proj["id"]))
        .where(BoqItem.item_code == "BOQ-006")
    )
    matches = db_session.scalars(
        select(ItemMatch).where(ItemMatch.boq_item_id == boq_006.id)
    ).all()
    # Find at least one match to a 'coil' quote item.
    coil_hits = []
    for m in matches:
        q = db_session.get(QuoteItem, m.quote_item_id)
        if q and (q.unit or "").lower() == "coil":
            coil_hits.append(m)
    assert coil_hits, "expected at least one match to a coil-unit quote item"
    assert all(m.unit_mismatch is True for m in coil_hits)


def test_quantity_mismatch_is_flagged_for_short_quote(client, db_session):
    """BOQ-009 (240 m) vs Meridian L9 (200 m) → quantity_mismatch."""
    proj = _prepare_full_project(
        client, "Quantity mismatch", ["quotation_meridian.pdf"],
    )
    resp = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    assert resp.status_code == 200

    boq_009 = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(proj["id"]))
        .where(BoqItem.item_code == "BOQ-009")
    )
    matches = db_session.scalars(
        select(ItemMatch).where(ItemMatch.boq_item_id == boq_009.id)
    ).all()
    assert matches, "expected at least one match for BOQ-009"
    tray_hits = []
    for m in matches:
        q = db_session.get(QuoteItem, m.quote_item_id)
        if q and "tray" in (q.description or "").lower():
            tray_hits.append(m)
    assert tray_hits
    assert all(m.quantity_mismatch is True for m in tray_hits)


# ---- Status-not-auto-confirmed ----------------------------------------------


def test_similarity_never_implies_technical_compliance(client, db_session):
    """Every row the matcher writes has status='suggested', never 'confirmed'.

    Includes the deliberate 3P-vs-4P near-miss between BOQ-002 and Volteq L2.
    """
    proj = _prepare_full_project(client, "Suggested only", ["quotation_volteq.pdf"])
    resp = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3})
    assert resp.status_code == 200
    rows = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"]))
    ).all()
    assert rows
    assert all(m.status == "suggested" for m in rows), (
        "matcher must never auto-confirm; compliance is a human decision"
    )


# ---- Edge cases --------------------------------------------------------------


def test_project_without_items_returns_empty_result_with_warning(client):
    proj = _create_project(client, name="Empty project")
    resp = client.post(f"/projects/{proj['id']}/matches/suggest")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["suggestions_created"] == 0
    assert body["suggestions_updated"] == 0
    assert "no_boq_items_with_description" in body["warnings"]


def test_project_with_boq_but_no_quotes_returns_warning(client):
    proj = _create_project(client, name="BOQ only")
    _upload_extract_parse(client, proj["id"], "boq.pdf", "boq")
    resp = client.post(f"/projects/{proj['id']}/matches/suggest")
    assert resp.status_code == 200
    body = resp.json()
    assert body["suggestions_created"] == 0
    assert "no_quote_items_with_description" in body["warnings"]


def test_missing_description_items_are_skipped_with_warning(client, db_session):
    """BOQ items with blank descriptions must be skipped, not crash the matcher."""
    proj = _prepare_full_project(
        client, "Blank-desc BOQ", ["quotation_volteq.pdf"],
    )
    # Force an existing BOQ item to have no description.
    row = db_session.scalars(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(proj["id"]))
        .limit(1)
    ).first()
    row.description = None
    row.specification = None
    db_session.flush()

    resp = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 2})
    assert resp.status_code == 200
    body = resp.json()
    assert any(w.startswith("boq_items_without_description:") for w in body["warnings"])
    assert body["suggestions_created"] > 0


def test_suggest_matches_on_unknown_project_returns_404(client):
    resp = client.post(f"/projects/{uuid.uuid4()}/matches/suggest")
    assert resp.status_code == 404


def test_suggest_matches_rejects_out_of_range_top_k(client):
    proj = _create_project(client, name="Bad top_k")
    r1 = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 0})
    r2 = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 11})
    assert r1.status_code == 422
    assert r2.status_code == 422


# ---- Idempotency + transaction safety ---------------------------------------


def test_suggest_matches_is_idempotent_on_repeat(client, db_session):
    proj = _prepare_full_project(client, "Idempotent", ["quotation_volteq.pdf"])
    first = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 2})
    assert first.status_code == 200
    first_count = first.json()["suggestions_created"]

    second = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 2})
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["suggestions_created"] == 0  # no new rows
    assert second_body["suggestions_updated"] == first_count  # same keys refreshed

    rows = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"]))
    ).all()
    assert len(rows) == first_count  # no duplicates


def test_suggest_matches_preserves_confirmed_decisions(client, db_session):
    proj = _prepare_full_project(client, "Preserve confirmed", ["quotation_volteq.pdf"])
    first = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})
    assert first.status_code == 200

    # Confirm one of the matches
    one = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"])).limit(1)
    ).first()
    confirm = client.post(
        f"/matches/{one.id}/confirm",
        json={"reviewer": "Gyan", "notes": "verified against datasheet"},
    )
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "confirmed"

    # Re-run suggest; confirmed row must stay confirmed, counter reports it preserved.
    second = client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})
    assert second.status_code == 200
    body = second.json()
    assert body["confirmed_preserved"] >= 1

    db_session.refresh(one)
    assert one.status == "confirmed"
    assert one.confirmed_by == "Gyan"


def test_suggest_matches_preserves_rejected_decisions(client, db_session):
    proj = _prepare_full_project(client, "Preserve rejected", ["quotation_volteq.pdf"])
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})

    one = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"])).limit(1)
    ).first()
    reject = client.post(
        f"/matches/{one.id}/reject",
        json={"reviewer": "Gyan", "notes": "wrong pole count"},
    )
    assert reject.status_code == 200, reject.text
    assert reject.json()["status"] == "rejected"

    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})
    db_session.refresh(one)
    assert one.status == "rejected"
    assert one.rejected_by == "Gyan"


# ---- Transaction rollback on mid-run failure --------------------------------


def test_suggest_matches_rolls_back_on_mid_run_failure(
    client, db_session, monkeypatch,
):
    """Inject a failure after a few rows have been staged; confirm the whole
    transaction rolls back so no partial item_match rows remain in the DB.

    Strategy: monkeypatch the service's internal ``_clamp_score`` helper so
    it raises on the 4th call. By that point ``suggest_matches()`` has already
    issued ``db.add()`` for several ItemMatch objects. The endpoint's
    ``try/except`` must catch the exception, call ``db.rollback()``, and
    return HTTP 500 — leaving zero matches persisted for this project.
    """
    proj = _prepare_full_project(
        client, "Rollback test", ["quotation_volteq.pdf"],
    )
    # Baseline: no matches exist for this project yet.
    db_session.expire_all()
    existing = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"]))
    ).all()
    assert existing == []

    import app.services.matching as matching_module

    call_count = {"n": 0}
    real_clamp = matching_module._clamp_score

    def flaky_clamp(score):
        call_count["n"] += 1
        if call_count["n"] > 3:
            raise RuntimeError("simulated persistence failure")
        return real_clamp(score)

    monkeypatch.setattr(matching_module, "_clamp_score", flaky_clamp)

    resp = client.post(
        f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3},
    )
    assert resp.status_code == 500, resp.text
    assert resp.json()["detail"] == "matching_failed"

    # Sanity: the fault actually fired mid-run (not before the loop started).
    assert call_count["n"] > 3, "monkeypatch didn't fire — test is not exercising the path"

    # The real assertion: after rollback, nothing persisted.
    db_session.expire_all()
    leftover = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"]))
    ).all()
    assert len(leftover) == 0, (
        f"expected 0 rows after rollback, found {len(leftover)} — partial write leaked"
    )


# ---- Confirm / reject metadata ----------------------------------------------


def test_confirm_match_records_reviewer_and_timestamp(client, db_session):
    proj = _prepare_full_project(client, "Confirm meta", ["quotation_volteq.pdf"])
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})

    m = db_session.scalars(
        select(ItemMatch).where(ItemMatch.project_id == uuid.UUID(proj["id"])).limit(1)
    ).first()
    resp = client.post(
        f"/matches/{m.id}/confirm",
        json={"reviewer": "Alice"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["confirmed_by"] == "Alice"
    assert body["confirmed_at"] is not None
    assert body["rejected_by"] is None
    assert body["rejected_at"] is None


def test_review_unknown_match_returns_404(client):
    bad_id = uuid.uuid4()
    r1 = client.post(f"/matches/{bad_id}/confirm", json={"reviewer": "X"})
    r2 = client.post(f"/matches/{bad_id}/reject", json={"reviewer": "X"})
    assert r1.status_code == 404
    assert r2.status_code == 404


def test_list_matches_returns_disclaimer_and_rows(client, db_session):
    proj = _prepare_full_project(client, "List matches", ["quotation_volteq.pdf"])
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 2})

    resp = client.get(f"/projects/{proj['id']}/matches")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "Similarity measures text overlap only" in body["disclaimer"]
    assert len(body["matches"]) > 0
    # Sorted by score desc
    scores = [m["similarity_score"] for m in body["matches"]]
    assert scores == sorted(scores, reverse=True)
    # Confidence band reported
    assert all(m["confidence_band"] in {"low", "medium", "high"} for m in body["matches"])


# ---- Unit-mismatch confirmation safeguard ------------------------------------


def _first_coil_match(db_session, project_id: str):
    """Return (BoqItem BOQ-006, coil-unit ItemMatch) from a seeded project."""
    boq = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(project_id))
        .where(BoqItem.item_code == "BOQ-006")
    )
    assert boq is not None
    matches = db_session.scalars(
        select(ItemMatch).where(ItemMatch.boq_item_id == boq.id)
    ).all()
    for m in matches:
        q = db_session.get(QuoteItem, m.quote_item_id)
        if q and (q.unit or "").lower() == "coil":
            assert m.unit_mismatch is True
            return boq, m
    raise AssertionError("no coil-unit ItemMatch found in seeded project")


def test_confirm_unit_mismatch_without_ack_returns_409(client, db_session):
    proj = _prepare_full_project(
        client, "Ack gate missing", ["quotation_northstar.pdf"],
    )
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    _, m = _first_coil_match(db_session, proj["id"])

    resp = client.post(
        f"/matches/{m.id}/confirm",
        json={"reviewer": "Gyan"},  # acknowledge_unit_mismatch omitted
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "unit_mismatch_requires_acknowledgement"
    assert detail["unit_mismatch"] is True
    assert detail["match_id"] == str(m.id)

    # DB untouched: still 'suggested', no confirmed_by stamp.
    db_session.expire_all()
    reread = db_session.get(ItemMatch, m.id)
    assert reread.status == "suggested"
    assert reread.confirmed_by is None


def test_confirm_unit_mismatch_with_explicit_ack_succeeds_and_audits(
    client, db_session,
):
    proj = _prepare_full_project(
        client, "Ack gate explicit", ["quotation_northstar.pdf"],
    )
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    _, m = _first_coil_match(db_session, proj["id"])

    resp = client.post(
        f"/matches/{m.id}/confirm",
        json={
            "reviewer": "Gyan",
            "notes": "Converted 500 m per coil off-line.",
            "acknowledge_unit_mismatch": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["confirmed_by"] == "Gyan"
    # Audit prefix carries the reviewer identity and is preserved alongside
    # the reviewer's own notes.
    assert body["notes"].startswith("[ack:unit_mismatch by Gyan at ")
    assert "Converted 500 m per coil off-line." in body["notes"]
    # Acknowledgement must NOT clear the mismatch flag — downstream safeguards
    # read it directly.
    assert body["unit_mismatch"] is True


def test_confirm_normal_match_does_not_require_ack(client, db_session):
    """BOQ-001 ↔ matching quote (no unit mismatch) still confirms with just a reviewer."""
    proj = _prepare_full_project(
        client, "No ack needed", ["quotation_volteq.pdf"],
    )
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 1})
    clean_match = db_session.scalar(
        select(ItemMatch)
        .where(ItemMatch.project_id == uuid.UUID(proj["id"]))
        .where(ItemMatch.unit_mismatch.is_(False))
        .where(ItemMatch.quantity_mismatch.is_(False))
    )
    assert clean_match is not None

    resp = client.post(
        f"/matches/{clean_match.id}/confirm",
        json={"reviewer": "Alice"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "confirmed"
    # No audit prefix because there's nothing to acknowledge.
    assert body["notes"] is None or not body["notes"].startswith("[ack:unit_mismatch")


def test_reconfirm_already_confirmed_mismatch_with_ack_preserves_original_audit(
    client, db_session,
):
    """Retroactive-ack path: original confirmed_by / confirmed_at preserved;
    notes gains the audit prefix without losing prior user text."""
    from datetime import datetime, timezone
    proj = _prepare_full_project(
        client, "Retroactive ack", ["quotation_northstar.pdf"],
    )
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    _, m = _first_coil_match(db_session, proj["id"])
    # Simulate a row that was confirmed before the gate existed.
    orig_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    m.status = "confirmed"
    m.confirmed_by = "OriginalReviewer"
    m.confirmed_at = orig_at
    m.notes = "Pre-existing reviewer note"
    db_session.commit()

    resp = client.post(
        f"/matches/{m.id}/confirm",
        json={"reviewer": "Gyan", "acknowledge_unit_mismatch": True},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["confirmed_by"] == "OriginalReviewer"
    # Compare instants, not string shapes — server/client timezones may differ.
    assert datetime.fromisoformat(body["confirmed_at"]) == orig_at
    assert body["notes"].startswith("[ack:unit_mismatch by Gyan at ")
    assert "Pre-existing reviewer note" in body["notes"]
    assert body["unit_mismatch"] is True

    # Second ack-POST is idempotent: no double-prefix.
    resp2 = client.post(
        f"/matches/{m.id}/confirm",
        json={"reviewer": "Dana", "acknowledge_unit_mismatch": True},
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["confirmed_by"] == "OriginalReviewer"
    # Still exactly one ack line at the start of notes.
    assert body2["notes"].count("[ack:unit_mismatch") == 1


def test_reconfirm_already_confirmed_mismatch_without_ack_still_409(
    client, db_session,
):
    """The retroactive path is still gated — missing ack returns 409."""
    from datetime import datetime, timezone
    proj = _prepare_full_project(
        client, "Retroactive gate", ["quotation_northstar.pdf"],
    )
    client.post(f"/projects/{proj['id']}/matches/suggest", json={"top_k": 5})
    _, m = _first_coil_match(db_session, proj["id"])
    m.status = "confirmed"
    m.confirmed_by = "OriginalReviewer"
    m.confirmed_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    m.notes = None
    db_session.commit()

    resp = client.post(
        f"/matches/{m.id}/confirm",
        json={"reviewer": "Gyan"},  # no ack flag
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "unit_mismatch_requires_acknowledgement"
    # Row untouched.
    db_session.expire_all()
    reread = db_session.get(ItemMatch, m.id)
    assert reread.confirmed_by == "OriginalReviewer"
    assert reread.notes is None


def test_acknowledged_unit_mismatch_still_blocks_cost_comparison_downstream(
    db_session,
):
    """Even with the ack, DecisionTrace's _supplier_coverage must still refuse
    to include this match in a cost total. Pure-function test — no HTTP."""
    from decimal import Decimal
    from app.services.decisiontrace import _supplier_coverage

    boq_id = uuid.uuid4()
    quote = QuoteItem(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        source_document_id=uuid.uuid4(),
        line_no=1,
        description="Cable",
        quantity=Decimal("500"),
        unit="coil",
        unit_price=Decimal("11800"),
        currency="USD",
    )
    match = ItemMatch(
        id=uuid.uuid4(),
        project_id=quote.project_id,
        boq_item_id=boq_id,
        quote_item_id=quote.id,
        similarity_score=Decimal("0.9"),
        status="confirmed",
        unit_mismatch=True,
        quantity_mismatch=False,
        notes="[ack:unit_mismatch by Alice at 2026-11-22T00:00:00+00:00]",
    )

    ok, detail, currency = _supplier_coverage(
        confirmed=[match],
        quotes_by_id={quote.id: quote},
        all_boq_ids={boq_id},
    )
    assert ok is False
    assert detail["reason"] == "unit_or_quantity_mismatch"
    assert detail["item_match_id"] == str(match.id)
    assert currency is None
