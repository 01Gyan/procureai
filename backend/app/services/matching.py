"""BOQ ↔ Quotation item matching via TF-IDF + cosine similarity.

Deliberately narrow:
  - Scores text overlap only. Never claims technical compliance.
  - Scores are clamped to [0, 1] at the service boundary (defence-in-depth —
    cosine over non-negative TF-IDF vectors is natively in that range, but
    numeric drift on dtype conversions can produce 1.0000000002).
  - Writes go through the caller's session and are not committed here. The
    API layer wraps the whole run in a single transaction so a mid-run
    failure leaves the database untouched.
  - Previously-confirmed or -rejected matches are preserved on re-run; the
    matcher only touches rows currently in 'suggested' status (or creates
    new ones).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable
from uuid import UUID

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem


# --- Public result type ------------------------------------------------------


@dataclass
class SuggestOutcome:
    created: int
    updated: int
    confirmed_preserved: int
    rejected_preserved: int
    warnings: list[str]


# --- Text + mismatch helpers -------------------------------------------------


def _item_text(item: BoqItem | QuoteItem) -> str:
    """Return a non-empty searchable text, or '' if the row has no meaningful text."""
    desc = (getattr(item, "description", None) or "").strip()
    spec = (getattr(item, "specification", None) or "").strip()
    return (desc + " " + spec).strip()


def _unit_mismatch(boq: BoqItem, quote: QuoteItem) -> bool:
    """Exact comparison of normalized units. No conversion — mismatch is honest."""
    bu = (boq.unit or "").strip().lower()
    qu = (quote.unit or "").strip().lower()
    if not bu or not qu:
        return False  # can't tell — unknown ≠ mismatch
    return bu != qu


def _quantity_mismatch(boq: BoqItem, quote: QuoteItem) -> bool:
    """Exact Decimal comparison. Nulls on either side → not a mismatch (unknown)."""
    if boq.quantity is None or quote.quantity is None:
        return False
    return boq.quantity != quote.quantity


def _clamp_score(raw: float) -> Decimal:
    """Clamp to [0, 1] and round to 4 decimals. Defence-in-depth: the DB
    also enforces this via a CHECK constraint."""
    if raw < 0.0:
        raw = 0.0
    elif raw > 1.0:
        raw = 1.0
    return Decimal(f"{raw:.4f}")


# --- The core routine --------------------------------------------------------


def suggest_matches(
    db: Session, project_id: UUID, *, top_k: int = 3,
) -> SuggestOutcome:
    """Compute top-k quote matches per BOQ item for a project.

    Caller is responsible for committing / rolling back. This function only
    stages inserts/updates on the session. It raises on invalid input; it
    does not swallow DB errors.
    """
    if top_k < 1:
        raise ValueError("top_k must be at least 1")

    boq_items: list[BoqItem] = list(db.scalars(
        select(BoqItem).where(BoqItem.project_id == project_id)
    ).all())
    quote_items: list[QuoteItem] = list(db.scalars(
        select(QuoteItem).where(QuoteItem.project_id == project_id)
    ).all())

    warnings: list[str] = []

    valid_boq = [b for b in boq_items if _item_text(b)]
    valid_quote = [q for q in quote_items if _item_text(q)]

    skipped_boq = len(boq_items) - len(valid_boq)
    skipped_quote = len(quote_items) - len(valid_quote)
    if skipped_boq:
        warnings.append(f"boq_items_without_description:{skipped_boq}")
    if skipped_quote:
        warnings.append(f"quote_items_without_description:{skipped_quote}")

    if not valid_boq:
        warnings.append("no_boq_items_with_description")
        return SuggestOutcome(0, 0, 0, 0, warnings)
    if not valid_quote:
        warnings.append("no_quote_items_with_description")
        return SuggestOutcome(0, 0, 0, 0, warnings)

    boq_texts = [_item_text(b) for b in valid_boq]
    quote_texts = [_item_text(q) for q in valid_quote]

    # Short English stopwords + conservative token pattern. ngram 1–2 captures
    # enough domain phrasing ("4 pole", "mccb 100a") without exploding the
    # vocabulary for a demo-scale corpus.
    vectorizer = TfidfVectorizer(
        lowercase=True,
        stop_words="english",
        token_pattern=r"(?u)\b[A-Za-z0-9][A-Za-z0-9]+\b",
        ngram_range=(1, 2),
    )
    tfidf = vectorizer.fit_transform(boq_texts + quote_texts)
    boq_vecs = tfidf[: len(valid_boq)]
    quote_vecs = tfidf[len(valid_boq):]
    sim_matrix = cosine_similarity(boq_vecs, quote_vecs)  # shape (B, Q)

    effective_k = min(top_k, len(valid_quote))
    created = updated = confirmed_preserved = rejected_preserved = 0

    # Preload existing matches for this project in one query so we don't
    # issue B*k SELECTs.
    existing_rows = db.scalars(
        select(ItemMatch).where(ItemMatch.project_id == project_id)
    ).all()
    existing_by_key: dict[tuple[UUID, UUID], ItemMatch] = {
        (m.boq_item_id, m.quote_item_id): m for m in existing_rows
    }

    for i, boq in enumerate(valid_boq):
        scores = sim_matrix[i]
        # argsort returns ascending; take last k and reverse for top-k descending
        top_indices: Iterable[int] = np.argsort(scores, kind="stable")[-effective_k:][::-1]
        for j in top_indices:
            quote = valid_quote[int(j)]
            score = _clamp_score(float(scores[int(j)]))
            qmis = _quantity_mismatch(boq, quote)
            umis = _unit_mismatch(boq, quote)

            key = (boq.id, quote.id)
            existing = existing_by_key.get(key)

            if existing is None:
                db.add(ItemMatch(
                    project_id=project_id,
                    boq_item_id=boq.id,
                    quote_item_id=quote.id,
                    similarity_score=score,
                    status=MatchStatus.SUGGESTED.value,
                    quantity_mismatch=qmis,
                    unit_mismatch=umis,
                ))
                created += 1
            elif existing.status == MatchStatus.SUGGESTED.value:
                # Refresh the score + mismatch flags on re-run.
                existing.similarity_score = score
                existing.quantity_mismatch = qmis
                existing.unit_mismatch = umis
                updated += 1
            elif existing.status == MatchStatus.CONFIRMED.value:
                confirmed_preserved += 1
            elif existing.status == MatchStatus.REJECTED.value:
                rejected_preserved += 1
            # else: unknown status, leave untouched

    return SuggestOutcome(
        created=created,
        updated=updated,
        confirmed_preserved=confirmed_preserved,
        rejected_preserved=rejected_preserved,
        warnings=warnings,
    )
