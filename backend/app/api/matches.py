"""HTTP routes for BOQ ↔ Quotation item matching.

Boundaries enforced here:
  - The matcher only writes `status='suggested'`. Human review is required to
    move a row to 'confirmed' or 'rejected'.
  - Each /suggest run is wrapped in a single transaction — on any failure the
    database stays in the state it was before the call.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

# Matches the exact audit prefix the confirm handler writes. Used to detect
# whether an already-confirmed row has already been acknowledged, so we can
# keep re-confirmation idempotent and avoid double-prefixing user notes that
# happen to start with '['.
_ACK_PREFIX_RE = re.compile(r"^\[ack:unit_mismatch\s")

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.item_match import ItemMatch, MatchStatus
from app.models.project import Project
from app.schemas.matching import (
    SIMILARITY_DISCLAIMER,
    ItemMatchRead,
    MatchListResult,
    ReviewMatchInput,
    SuggestMatchesInput,
    SuggestMatchesResult,
)
from app.services.matching import suggest_matches

router = APIRouter(tags=["matches"])


@router.post(
    "/projects/{project_id}/matches/suggest",
    response_model=SuggestMatchesResult,
)
def suggest_project_matches(
    project_id: uuid.UUID,
    payload: SuggestMatchesInput | None = None,
    db: Session = Depends(get_db),
) -> SuggestMatchesResult:
    """Generate TF-IDF/cosine match suggestions for a project.

    Transaction-safe: either the full set of suggestions is persisted or
    nothing changes. Prior ``confirmed`` / ``rejected`` rows are preserved.
    """
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )

    top_k = (payload.top_k if payload is not None else 3)
    prune_stale = (payload.prune_stale_suggested if payload is not None else False)
    try:
        outcome = suggest_matches(
            db, project_id, top_k=top_k,
            prune_stale_suggested=prune_stale,
        )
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
            detail="matching_failed",
        )

    return SuggestMatchesResult(
        project_id=project_id,
        suggestions_created=outcome.created,
        suggestions_updated=outcome.updated,
        suggestions_pruned=outcome.pruned_stale,
        confirmed_preserved=outcome.confirmed_preserved,
        rejected_preserved=outcome.rejected_preserved,
        warnings=outcome.warnings,
    )


@router.get(
    "/projects/{project_id}/matches",
    response_model=MatchListResult,
)
def list_project_matches(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> MatchListResult:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    rows = db.scalars(
        select(ItemMatch)
        .where(ItemMatch.project_id == project_id)
        .order_by(ItemMatch.similarity_score.desc())
    ).all()
    return MatchListResult(
        project_id=project_id,
        matches=[ItemMatchRead.model_validate(r) for r in rows],
        disclaimer=SIMILARITY_DISCLAIMER,
    )


@router.post(
    "/matches/{match_id}/confirm",
    response_model=ItemMatchRead,
    responses={
        409: {
            "description": (
                "Match has unit_mismatch=true and the body did not include "
                "acknowledge_unit_mismatch=true."
            ),
        },
    },
)
def confirm_match(
    match_id: uuid.UUID,
    payload: ReviewMatchInput,
    db: Session = Depends(get_db),
) -> ItemMatchRead:
    m = db.get(ItemMatch, match_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )
    # Gate: unit mismatches require an explicit reviewer acknowledgement before
    # the match can move to 'confirmed'. The flag is advisory — it does NOT
    # make the match eligible for price comparison; DecisionTrace, anomaly and
    # RiskGraph continue to read ``m.unit_mismatch`` directly and will still
    # drop / flag the row.
    if m.unit_mismatch and not payload.acknowledge_unit_mismatch:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "unit_mismatch_requires_acknowledgement",
                "message": (
                    "This match has unit_mismatch=true (e.g. BOQ metres vs "
                    "quote coils). Resubmit with acknowledge_unit_mismatch=true "
                    "if the reviewer has verified the compatibility manually. "
                    "Acknowledgement does NOT enable automatic unit conversion "
                    "or lift cost-comparison safeguards."
                ),
                "match_id": str(m.id),
                "unit_mismatch": True,
            },
        )
    was_already_confirmed = m.status == MatchStatus.CONFIRMED.value
    already_acked = bool(m.notes) and _ACK_PREFIX_RE.match(m.notes) is not None

    # Preserve original confirmed_by / confirmed_at on re-confirmation
    # (retroactive-ack path); overwrite only on first confirm.
    m.status = MatchStatus.CONFIRMED.value
    if not was_already_confirmed:
        m.confirmed_by = payload.reviewer
        m.confirmed_at = datetime.now(timezone.utc)
        m.rejected_by = None
        m.rejected_at = None

    # Audit line: prepend to notes only for mismatched matches that aren't
    # already acknowledged. Idempotent re-posts don't double-prefix.
    ack_line = (
        f"[ack:unit_mismatch by {payload.reviewer} "
        f"at {datetime.now(timezone.utc).isoformat()}]"
        if m.unit_mismatch and not already_acked
        else None
    )
    if ack_line is not None:
        # payload.notes wins over existing notes; if neither supplied, keep
        # the existing notes under the ack line.
        base = payload.notes if payload.notes is not None else (
            m.notes if was_already_confirmed else None
        )
        m.notes = f"{ack_line}\n{base}" if base else ack_line
    elif payload.notes is not None:
        m.notes = payload.notes
    db.commit()
    db.refresh(m)
    return ItemMatchRead.model_validate(m)


@router.post("/matches/{match_id}/reject", response_model=ItemMatchRead)
def reject_match(
    match_id: uuid.UUID,
    payload: ReviewMatchInput,
    db: Session = Depends(get_db),
) -> ItemMatchRead:
    m = db.get(ItemMatch, match_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )
    m.status = MatchStatus.REJECTED.value
    m.rejected_by = payload.reviewer
    m.rejected_at = datetime.now(timezone.utc)
    m.confirmed_by = None
    m.confirmed_at = None
    if payload.notes is not None:
        m.notes = payload.notes
    db.commit()
    db.refresh(m)
    return ItemMatchRead.model_validate(m)
