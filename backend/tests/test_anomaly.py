"""Anomaly scan tests — MAD, MAD=0, Isolation Forest, missing/mixed currencies,
insufficient peers, confirmed-only guard, review preservation."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.models.anomaly_flag import AnomalyFlag
from app.models.boq_item import BoqItem
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem

DATASET_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source"
)
PDF_DIR = DATASET_DIR / "pdf"


# ---- Setup -------------------------------------------------------------------


def _create_project(v2_buyer_client, name: str) -> dict:
    r = v2_buyer_client.post("/projects", json={"name": name})
    assert r.status_code == 201
    return r.json()


def _upload_extract_parse(client, v2_buyer_client, project_id: str, filename: str, doc_type: str) -> None:
    pdf_bytes = (PDF_DIR / filename).read_bytes()
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    assert v2_buyer_client.post(f"/documents/{doc_id}/extract").status_code == 200
    assert v2_buyer_client.post(f"/documents/{doc_id}/parse-items").status_code == 200


def _prepare(client, v2_buyer_client, db_session, name: str, quotations: list[str]) -> dict:
    proj = _create_project(v2_buyer_client, name)
    _upload_extract_parse(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")
    for q in quotations:
        _upload_extract_parse(client, v2_buyer_client, proj["id"], q, "quotation")
    sug = v2_buyer_client.post(
        f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3},
    )
    assert sug.status_code == 200
    return proj


def _confirm_line_parity_match(
    client, v2_buyer_client, db_session, project_id: str, boq_code: str, quotation_ref_prefix: str,
) -> str:
    boq = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(project_id))
        .where(BoqItem.item_code == boq_code)
    )
    candidates = db_session.scalars(
        select(ItemMatch).where(ItemMatch.boq_item_id == boq.id)
    ).all()
    for m in candidates:
        q = db_session.get(QuoteItem, m.quote_item_id)
        if (
            q and q.line_no == boq.line_no
            and (q.quotation_ref or "").startswith(quotation_ref_prefix)
        ):
            # Some fixture matches carry unit_mismatch=True (Northstar's coil
            # row). The confirm endpoint now requires an explicit
            # acknowledgement for those — see /matches/{id}/confirm. This
            # does NOT lift any downstream safeguard.
            body = {"reviewer": "Gyan"}
            if m.unit_mismatch:
                body["acknowledge_unit_mismatch"] = True
            r = v2_buyer_client.post(f"/matches/{m.id}/confirm", json=body)
            assert r.status_code == 200
            return str(m.id)
    raise AssertionError(f"no match to confirm for {boq_code} / {quotation_ref_prefix}")


# ---- Service unit tests (small deterministic inputs) -------------------------


def test_mad_flags_high_outlier():
    from app.services.anomaly import _score_mad
    import numpy as np

    # Build three fake quote items with prices 235, 236, 450 (Volteq cable case).
    class Fake:
        def __init__(self, i):
            self.id = uuid.uuid4()
            self._i = i

    rows = [(Fake(0), Decimal("235")), (Fake(1), Decimal("236")), (Fake(2), Decimal("450"))]
    flagged = _score_mad(rows, np.array([235.0, 236.0, 450.0]))
    assert len(flagged) == 1
    quote, method, score, reason = flagged[0]
    assert method == "mad"
    assert reason == "high_outlier_vs_peers"
    assert score is not None and score > Decimal("3.0")


def test_mad_flags_low_outlier():
    from app.services.anomaly import _score_mad
    import numpy as np

    class Fake:
        def __init__(self, i):
            self.id = uuid.uuid4()

    rows = [(Fake(0), Decimal("520000")), (Fake(1), Decimal("480000")), (Fake(2), Decimal("215000"))]
    flagged = _score_mad(rows, np.array([520000.0, 480000.0, 215000.0]))
    reasons = {reason for _, _, _, reason in flagged}
    assert "low_outlier_vs_peers" in reasons


def test_mad_zero_identical_peers_no_flag():
    from app.services.anomaly import _score_mad
    import numpy as np

    class Fake:
        def __init__(self, i):
            self.id = uuid.uuid4()

    rows = [(Fake(0), Decimal("100")), (Fake(1), Decimal("100")), (Fake(2), Decimal("100"))]
    flagged = _score_mad(rows, np.array([100.0, 100.0, 100.0]))
    assert flagged == []


def test_mad_zero_asymmetric_group_flags_with_null_score():
    """[100, 100, 150] — MAD is 0, so the 150 is flagged with method=mad_zero
    and no numeric score."""
    from app.services.anomaly import _score_mad
    import numpy as np

    class Fake:
        def __init__(self, i):
            self.id = uuid.uuid4()
            self._i = i

    rows = [(Fake(0), Decimal("100")), (Fake(1), Decimal("100")), (Fake(2), Decimal("150"))]
    flagged = _score_mad(rows, np.array([100.0, 100.0, 150.0]))
    assert len(flagged) == 1
    _, method, score, reason = flagged[0]
    assert method == "mad_zero"
    assert score is None
    assert reason == "high_outlier_vs_identical_peers"


def test_isolation_forest_executes_on_large_group():
    """Code-path verification only — not a statistical validation. Twelve
    synthetic prices with one clear outlier at 1000 vs cluster near 100."""
    from app.services.anomaly import _score_isolation_forest
    import numpy as np

    class Fake:
        def __init__(self, p):
            self.id = uuid.uuid4()
            self._p = p

    prices = [99, 100, 101, 100, 99, 100, 101, 100, 99, 100, 101, 1000]
    rows = [(Fake(p), Decimal(str(p))) for p in prices]
    flagged = _score_isolation_forest(rows, np.array(prices, dtype=float))
    assert len(flagged) >= 1
    assert all(method == "isolation_forest" for _, method, _, _ in flagged)
    assert any(score is not None for _, _, score, _ in flagged)


# ---- End-to-end route tests --------------------------------------------------


def test_scan_flags_meridian_low_outlier_capacitor(client, v2_buyer_client, db_session):
    """BOQ-013 capacitor bank: Volteq 520k, Northstar 480k, Meridian 215k.

    All three suppliers quote the same unit (`nos`) and currency — no row is
    filtered out by Task 6's unit/qty-mismatch flags, so the peer group is a
    full three. The Meridian low outlier is well below the MAD z-score
    threshold and must be flagged.
    """
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly low outlier capacitor",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "NSE")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "MPS")

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["flags_created"] >= 1
    assert (
        "prompts for human review" in body["disclaimer"]
        or "not evidence of fraud" in body["disclaimer"]
    )

    meridian_q = db_session.scalar(
        select(QuoteItem)
        .where(QuoteItem.project_id == uuid.UUID(proj["id"]))
        .where(QuoteItem.line_no == 13)
        .where(QuoteItem.quotation_ref == "MPS/Q/2026/219")
    )
    flag = db_session.scalar(
        select(AnomalyFlag).where(AnomalyFlag.quote_item_id == meridian_q.id)
    )
    assert flag is not None
    assert flag.reason == "low_outlier_vs_peers"
    assert flag.method == "mad"
    assert flag.provisional is False
    assert flag.status == "open"


def test_scan_cable_group_has_too_few_peers_warning(client, v2_buyer_client, db_session):
    """After Northstar's coil row is filtered out, BOQ-006 is left with 2
    peers — honestly insufficient for a MAD call."""
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly cable too few peers",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "NSE")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "MPS")

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200
    body = r.json()
    assert any(
        w.startswith("insufficient_peers:boq_line_6")
        for w in body["warnings"]
    )


def test_scan_skips_unit_mismatch_rows(client, v2_buyer_client, db_session):
    """Northstar L6 unit=coil — matching flagged unit_mismatch → scan excludes."""
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly unit mismatch excluded",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "MPS")
    nse_match_id = _confirm_line_parity_match(
        client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "NSE",
    )
    nse_match = db_session.get(ItemMatch, uuid.UUID(nse_match_id))
    assert nse_match.unit_mismatch is True

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200

    # The coil-unit Northstar quote must NOT appear as a flag.
    northstar_q = db_session.scalar(
        select(QuoteItem)
        .where(QuoteItem.project_id == uuid.UUID(proj["id"]))
        .where(QuoteItem.line_no == 6)
        .where(QuoteItem.quotation_ref == "NSE-QT-2026-311")
    )
    assert db_session.scalar(
        select(AnomalyFlag).where(AnomalyFlag.quote_item_id == northstar_q.id)
    ) is None


def test_scan_confirmed_mode_warns_when_no_confirmed(client, v2_buyer_client, db_session):
    proj = _prepare(client, v2_buyer_client, db_session, "Anomaly no confirmed", ["quotation_volteq.pdf"])
    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["flags_created"] == 0
    assert "no_confirmed_matches" in body["warnings"]


def test_scan_all_mode_marks_provisional(client, v2_buyer_client, db_session):
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly all provisional",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    # No confirms at all — mode=all should still produce flags, all provisional.
    r = v2_buyer_client.post(
        f"/projects/{proj['id']}/anomalies/scan", json={"mode": "all"},
    )
    assert r.status_code == 200
    body = r.json()
    if body["flags_created"] > 0:
        flags = db_session.scalars(
            select(AnomalyFlag).where(AnomalyFlag.project_id == uuid.UUID(proj["id"]))
        ).all()
        assert all(f.provisional is True for f in flags)


def test_scan_missing_price_excluded_with_warning(client, v2_buyer_client, db_session):
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly missing price",
        ["quotation_volteq.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "MPS")
    # Null one of the prices directly in the DB.
    meridian_q = db_session.scalar(
        select(QuoteItem)
        .where(QuoteItem.project_id == uuid.UUID(proj["id"]))
        .where(QuoteItem.line_no == 6)
        .where(QuoteItem.quotation_ref == "MPS/Q/2026/219")
    )
    meridian_q.unit_price = None
    db_session.flush()

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200
    body = r.json()
    assert any(w.startswith("missing_price:") for w in body["warnings"])


def test_scan_mixed_currencies_warning_no_flags(client, v2_buyer_client, db_session):
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly mixed currencies",
        ["quotation_volteq.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-006", "MPS")
    # Force a currency split.
    meridian_q = db_session.scalar(
        select(QuoteItem)
        .where(QuoteItem.project_id == uuid.UUID(proj["id"]))
        .where(QuoteItem.line_no == 6)
        .where(QuoteItem.quotation_ref == "MPS/Q/2026/219")
    )
    meridian_q.currency = "USD"
    db_session.flush()

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    body = r.json()
    assert any(w.startswith("mixed_currencies_in_group:") for w in body["warnings"])
    # No flags for this group.
    flags = db_session.scalars(
        select(AnomalyFlag).where(AnomalyFlag.boq_item_id == meridian_q.source_document_id)
    ).all()
    assert not flags  # group was skipped


def test_scan_insufficient_peers_warning(client, v2_buyer_client, db_session):
    """A BOQ line confirmed against a single supplier → no peers to compare."""
    proj = _prepare(client, v2_buyer_client, db_session, "Anomaly insufficient peers", ["quotation_volteq.pdf"])
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-001", "VOLTEQ")

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200
    body = r.json()
    assert any(w.startswith("insufficient_peers:") for w in body["warnings"])
    assert body["flags_created"] == 0


def test_scan_review_preserved_on_rescan(client, v2_buyer_client, db_session):
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly review preserved",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    # BOQ-013 capacitor bank — three same-unit peers, Meridian low outlier.
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "NSE")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "MPS")

    v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    meridian_q = db_session.scalar(
        select(QuoteItem)
        .where(QuoteItem.project_id == uuid.UUID(proj["id"]))
        .where(QuoteItem.line_no == 13)
        .where(QuoteItem.quotation_ref == "MPS/Q/2026/219")
    )
    flag = db_session.scalar(
        select(AnomalyFlag).where(AnomalyFlag.quote_item_id == meridian_q.id)
    )
    assert flag is not None

    r = v2_buyer_client.post(
        f"/anomalies/{flag.id}/review",
        json={"status": "reviewed_issue", "reviewer": "Gyan", "notes": "price query"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "reviewed_issue"

    rescan = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert rescan.status_code == 200
    body = rescan.json()
    assert body["flags_preserved_reviewed"] >= 1

    db_session.refresh(flag)
    assert flag.status == "reviewed_issue"
    assert flag.reviewed_by == "Gyan"


def test_list_flags_endpoint(client, v2_buyer_client, db_session):
    proj = _prepare(
        client, v2_buyer_client, db_session, "Anomaly list",
        ["quotation_volteq.pdf", "quotation_northstar.pdf", "quotation_meridian.pdf"],
    )
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "VOLTEQ")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "NSE")
    _confirm_line_parity_match(client, v2_buyer_client, db_session, proj["id"], "BOQ-013", "MPS")
    v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")

    r = v2_buyer_client.get(f"/projects/{proj['id']}/anomaly-flags")
    assert r.status_code == 200
    body = r.json()
    assert "prompts for human review" in body["disclaimer"]
    assert len(body["flags"]) >= 1


def test_review_unknown_flag_returns_404(client, v2_buyer_client):
    r = v2_buyer_client.post(
        f"/anomalies/{uuid.uuid4()}/review",
        json={"status": "reviewed_ok", "reviewer": "x"},
    )
    assert r.status_code == 404
