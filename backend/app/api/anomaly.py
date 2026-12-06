"""Anomaly scan routes — price outliers per BOQ-grouped peer set."""

from __future__ import annotations

import statistics
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.anomaly_flag import AnomalyFlag
from app.models.item_match import ItemMatch, MatchStatus
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.schemas.anomaly import (
    ANOMALY_DISCLAIMER,
    AnomalyFlagListResult,
    AnomalyFlagRead,
    AnomalyReviewInput,
    AnomalyScanInput,
    AnomalyScanResult,
)
from app.services.anomaly import run_anomaly_scan

router = APIRouter(tags=["anomaly"])


# POST /projects/{id}/anomalies/scan — moved to
# app/api/write_v2.py::run_project_anomaly_scan_v2 (06E).
def run_project_anomaly_scan(
    project_id: uuid.UUID,
    payload: AnomalyScanInput | None = None,
    db: Session = Depends(get_db),
) -> AnomalyScanResult:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )

    mode = payload.mode if payload is not None else "confirmed"
    try:
        outcome = run_anomaly_scan(db, project_id, mode=mode)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc),
        )
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="anomaly_scan_failed",
        )

    return AnomalyScanResult(
        project_id=project_id,
        mode=mode,
        flags_created=outcome.flags_created,
        flags_updated=outcome.flags_updated,
        flags_preserved_reviewed=outcome.flags_preserved_reviewed,
        groups_scanned=outcome.groups_scanned,
        warnings=outcome.warnings,
    )


def _peer_stats(
    *,
    flag: AnomalyFlag,
    quotes_by_id: dict[uuid.UUID, QuoteItem],
    peers_by_boq: dict[uuid.UUID, list[tuple[ItemMatch, QuoteItem]]],
) -> tuple[Decimal | None, Decimal | None, str | None, Decimal | None, int]:
    """Return (unit_price, currency, unit, peer_median_price, peer_price_count).

    Comparability rules (mirrors the scan service):
      - same BOQ line
      - same currency
      - same unit
      - skip rows with ``unit_mismatch`` / ``quantity_mismatch`` on the match
      - respect ``flag.provisional``: non-provisional flags look only at
        confirmed peers; provisional flags also include suggested peers
      - ``peer_median_price`` is None when < 2 peers are available
    """
    flag_quote = quotes_by_id.get(flag.quote_item_id)
    unit_price = flag_quote.unit_price if flag_quote else None
    currency = flag_quote.currency if flag_quote else None
    unit = flag_quote.unit if flag_quote else None

    if flag_quote is None or currency is None or unit is None:
        return unit_price, currency, unit, None, 0

    candidates = peers_by_boq.get(flag.boq_item_id, [])
    allowed_statuses = (
        {MatchStatus.CONFIRMED.value, MatchStatus.SUGGESTED.value}
        if flag.provisional
        else {MatchStatus.CONFIRMED.value}
    )
    peers = [
        q for (m, q) in candidates
        if m.status in allowed_statuses
        and q.id != flag_quote.id
        and q.unit_price is not None
        and q.currency == currency
        and q.unit == unit
    ]
    count = len(peers)
    if count < 2:
        return unit_price, currency, unit, None, count
    prices = sorted(Decimal(q.unit_price) for q in peers)
    median = statistics.median(prices)
    # statistics.median of Decimals can return a Decimal or float — coerce.
    return unit_price, currency, unit, Decimal(str(median)), count


# GET /projects/{id}/anomaly-flags — moved to
# app/api/read_v2.py::list_project_flags_v2 (Phase 3.6e-06D).
def list_project_flags(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> AnomalyFlagListResult:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    flags = list(db.scalars(
        select(AnomalyFlag)
        .where(AnomalyFlag.project_id == project_id)
        .order_by(AnomalyFlag.created_at)
    ).all())

    # One batched quote + match preload per project; peer stats are O(n) per flag.
    quotes_by_id: dict[uuid.UUID, QuoteItem] = {}
    peers_by_boq: dict[uuid.UUID, list[tuple[ItemMatch, QuoteItem]]] = {}
    if flags:
        quotes_by_id = {
            q.id: q for q in db.scalars(
                select(QuoteItem).where(QuoteItem.project_id == project_id)
            ).all()
        }
        matches = db.scalars(
            select(ItemMatch).where(ItemMatch.project_id == project_id)
        ).all()
        for m in matches:
            if m.unit_mismatch or m.quantity_mismatch:
                continue
            q = quotes_by_id.get(m.quote_item_id)
            if q is None:
                continue
            peers_by_boq.setdefault(m.boq_item_id, []).append((m, q))

    out: list[AnomalyFlagRead] = []
    for f in flags:
        unit_price, currency, _unit, peer_median, peer_count = _peer_stats(
            flag=f, quotes_by_id=quotes_by_id, peers_by_boq=peers_by_boq,
        )
        # Stamp attributes on the ORM instance before serialisation.
        f.unit_price = unit_price  # type: ignore[attr-defined]
        f.currency = currency  # type: ignore[attr-defined]
        f.peer_median_price = peer_median  # type: ignore[attr-defined]
        f.peer_price_count = peer_count  # type: ignore[attr-defined]
        out.append(AnomalyFlagRead.model_validate(f))

    return AnomalyFlagListResult(
        project_id=project_id,
        flags=out,
        disclaimer=ANOMALY_DISCLAIMER,
    )


# POST /anomalies/{id}/review — moved to app/api/write_v2.py::review_flag_v2 (06E).
def review_flag(
    flag_id: uuid.UUID,
    payload: AnomalyReviewInput,
    db: Session = Depends(get_db),
) -> AnomalyFlagRead:
    flag = db.get(AnomalyFlag, flag_id)
    if flag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anomaly flag {flag_id} not found.",
        )
    flag.status = payload.status
    flag.reviewed_by = payload.reviewer
    flag.reviewed_at = datetime.now(timezone.utc)
    if payload.notes is not None:
        flag.notes = payload.notes
    db.commit()
    db.refresh(flag)
    return AnomalyFlagRead.model_validate(flag)
