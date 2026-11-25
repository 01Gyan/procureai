"""Price-anomaly scanning for BOQ-grouped quote items.

Strategy:
  - Peer group per BOQ line, built from item_match rows.
  - ``mode='confirmed'`` (default) uses only confirmed matches. ``mode='all'``
    includes suggested matches; every flag written then carries
    ``provisional=True`` so a reviewer can tell them apart.
  - Within a group we require identical currency AND identical unit. Mixed
    groups emit a warning and produce no flags — the system never silently
    normalises across incompatible bases.
  - Rows the matching stage flagged as ``unit_mismatch`` or
    ``quantity_mismatch`` are excluded before scoring.
  - ``n < 10``: MAD z-score (robust median-based score). If MAD = 0 (peers
    identical), rows differing from the median are flagged with
    ``method='mad_zero'`` and a NULL score — "different from a cluster of
    identical peers" is honest signal, just not a numeric z.
  - ``n >= 10``: scikit-learn ``IsolationForest(contamination='auto')``.
    The current synthetic dataset has only 3 suppliers per line, so this
    branch is exercised only by a synthetic test group; production
    validation waits for a real multi-supplier corpus.

A disclaimer is attached at the API layer: anomaly flags are prompts for
human review, not verdicts of fraud or overpricing.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.anomaly_flag import AnomalyFlag, AnomalyMethod, AnomalyStatus
from app.models.boq_item import BoqItem
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem


MAD_SMALL_SAMPLE_CUTOFF = 10  # n below this uses MAD; at/above uses Isolation Forest.
MAD_Z_THRESHOLD = Decimal("3.0")


@dataclass
class AnomalyOutcome:
    flags_created: int
    flags_updated: int
    flags_preserved_reviewed: int
    groups_scanned: int
    warnings: list[str]


def run_anomaly_scan(
    db: Session, project_id: UUID, *, mode: str = "confirmed",
) -> AnomalyOutcome:
    if mode not in {"confirmed", "all"}:
        raise ValueError(f"mode must be 'confirmed' or 'all', got {mode!r}")

    matches = list(db.scalars(
        select(ItemMatch).where(ItemMatch.project_id == project_id)
    ).all())

    allowed_statuses = (
        {MatchStatus.CONFIRMED.value}
        if mode == "confirmed"
        else {MatchStatus.CONFIRMED.value, MatchStatus.SUGGESTED.value}
    )
    usable = [
        m for m in matches
        if m.status in allowed_statuses
        and not m.quantity_mismatch
        and not m.unit_mismatch
    ]

    warnings: list[str] = []
    if not matches:
        warnings.append("no_matches_in_project")
        return AnomalyOutcome(0, 0, 0, 0, warnings)
    if not usable:
        warnings.append(
            "no_confirmed_matches" if mode == "confirmed" else "no_usable_matches"
        )
        return AnomalyOutcome(0, 0, 0, 0, warnings)

    # Preload existing flags by quote_item_id (unique).
    existing_rows = db.scalars(
        select(AnomalyFlag).where(AnomalyFlag.project_id == project_id)
    ).all()
    existing_by_quote: dict[UUID, AnomalyFlag] = {r.quote_item_id: r for r in existing_rows}

    # Preload quote items once.
    quote_ids = {m.quote_item_id for m in usable}
    quote_rows = db.scalars(
        select(QuoteItem).where(QuoteItem.id.in_(quote_ids))
    ).all()
    quotes_by_id = {q.id: q for q in quote_rows}

    # Group match rows by boq_item_id.
    groups: dict[UUID, list[ItemMatch]] = {}
    for m in usable:
        groups.setdefault(m.boq_item_id, []).append(m)

    boq_ids = list(groups.keys())
    boq_rows = db.scalars(select(BoqItem).where(BoqItem.id.in_(boq_ids))).all()
    boqs_by_id = {b.id: b for b in boq_rows}

    created = updated = preserved = groups_scanned = 0

    for boq_id, group_matches in groups.items():
        boq = boqs_by_id.get(boq_id)
        if boq is None:
            continue

        # Collect (quote_item, price); skip rows missing a unit_price.
        rows: list[tuple[QuoteItem, Decimal]] = []
        mode_tag = f"boq_line_{boq.line_no}"
        for m in group_matches:
            q = quotes_by_id.get(m.quote_item_id)
            if q is None:
                continue
            if q.unit_price is None:
                warnings.append(f"missing_price:{mode_tag}:quote_item={q.id}")
                continue
            rows.append((q, Decimal(q.unit_price)))

        if not rows:
            continue

        currencies = {(r[0].currency or "") for r in rows}
        units = {(r[0].unit or "") for r in rows}
        if len(currencies) > 1:
            warnings.append(f"mixed_currencies_in_group:{mode_tag}")
            continue
        if len(units) > 1:
            warnings.append(f"mixed_units_in_group:{mode_tag}")
            continue

        n = len(rows)
        # n<3 is too small for a statistical outlier call. We could compare
        # two values with a ratio check, but that's not an anomaly — it's a
        # difference. Warn honestly and move on.
        if n < 3:
            warnings.append(f"insufficient_peers:{mode_tag}:n={n}")
            continue

        groups_scanned += 1
        provisional = any(
            m.status == MatchStatus.SUGGESTED.value for m in group_matches
        )
        flagged = _score_group(rows)

        for quote_item, method, score, reason in flagged:
            key = quote_item.id
            existing = existing_by_quote.get(key)
            if existing is None:
                db.add(AnomalyFlag(
                    project_id=project_id,
                    boq_item_id=boq_id,
                    quote_item_id=quote_item.id,
                    method=method,
                    score=score,
                    reason=reason,
                    status=AnomalyStatus.OPEN.value,
                    provisional=provisional,
                    peer_group_size=n,
                ))
                created += 1
            elif existing.status != AnomalyStatus.OPEN.value:
                preserved += 1
            else:
                existing.method = method
                existing.score = score
                existing.reason = reason
                existing.provisional = provisional
                existing.peer_group_size = n
                updated += 1

    return AnomalyOutcome(
        flags_created=created,
        flags_updated=updated,
        flags_preserved_reviewed=preserved,
        groups_scanned=groups_scanned,
        warnings=warnings,
    )


def _score_group(
    rows: list[tuple[QuoteItem, Decimal]],
) -> list[tuple[QuoteItem, str, Decimal | None, str]]:
    """Return the subset of ``rows`` that are flagged, with (method, score, reason)."""
    n = len(rows)
    prices = np.array([float(p) for _, p in rows])

    if n < MAD_SMALL_SAMPLE_CUTOFF:
        return _score_mad(rows, prices)
    return _score_isolation_forest(rows, prices)


def _score_mad(
    rows: list[tuple[QuoteItem, Decimal]], prices: "np.ndarray",
) -> list[tuple[QuoteItem, str, Decimal | None, str]]:
    median = float(np.median(prices))
    deviations = np.abs(prices - median)
    mad = float(np.median(deviations))

    flagged: list[tuple[QuoteItem, str, Decimal | None, str]] = []
    if mad == 0.0:
        # All peers at the median; any row differing is honestly an outlier
        # but we can't put a numeric z on it. Record with a NULL score.
        for (quote, price), p in zip(rows, prices, strict=True):
            if p == median:
                continue
            reason = (
                "high_outlier_vs_identical_peers"
                if p > median
                else "low_outlier_vs_identical_peers"
            )
            flagged.append((quote, AnomalyMethod.MAD_ZERO.value, None, reason))
        return flagged

    threshold = float(MAD_Z_THRESHOLD)
    for (quote, price), p in zip(rows, prices, strict=True):
        z = 0.6745 * (p - median) / mad
        if abs(z) <= threshold:
            continue
        reason = "high_outlier_vs_peers" if z > 0 else "low_outlier_vs_peers"
        flagged.append((
            quote,
            AnomalyMethod.MAD.value,
            Decimal(f"{z:.4f}"),
            reason,
        ))
    return flagged


def _score_isolation_forest(
    rows: list[tuple[QuoteItem, Decimal]], prices: "np.ndarray",
) -> list[tuple[QuoteItem, str, Decimal | None, str]]:
    X = prices.reshape(-1, 1)
    model = IsolationForest(contamination="auto", random_state=42)
    predictions = model.fit_predict(X)
    scores = -model.decision_function(X)  # higher = more anomalous
    median = float(np.median(prices))

    flagged: list[tuple[QuoteItem, str, Decimal | None, str]] = []
    for (quote, _), pred, score, p in zip(rows, predictions, scores, prices, strict=True):
        if pred != -1:
            continue
        reason = (
            "high_outlier_vs_peers" if p > median else "low_outlier_vs_peers"
        )
        flagged.append((
            quote,
            AnomalyMethod.ISOLATION_FOREST.value,
            Decimal(f"{float(score):.4f}"),
            reason,
        ))
    return flagged
