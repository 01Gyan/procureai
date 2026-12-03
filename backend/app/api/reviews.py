"""RiskGraph, DecisionTrace scores, and reviewer decisions.

Approvals of ineligible or pending suppliers are rejected (HTTP 409). No
ordinary approval path can bypass the gate; a future override endpoint
will be a separate, authorised surface.

Race protection: POST review acquires a PostgreSQL advisory xact lock
keyed on (project_id, supplier_id) and re-computes eligibility inside the
locked transaction before persisting. Concurrent POSTs for the same
supplier serialise.

shortcut: reviewer identity is single-factor (shared credential). The
authenticated session's username is persisted — the request body's
``reviewer`` label is ignored. ``identity_verified=True`` on an
authenticated write attests only to a valid signed session; the
authoritative semantics are in ``REVIEW_IDENTITY_WARNING`` at
``schemas/review.py:28``, which every review response surfaces.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth import SessionUser, require_session
from app.db.session import get_db
from app.models.project import Project
from app.models.review import Review
from app.models.supplier import Supplier
from app.schemas.review import (
    IDENTITY_VERIFIED,
    ReviewCreate,
    ReviewCreateResponse,
    ReviewListResponse,
    ReviewRead,
    RiskGraphResponse,
    ScoresResponse,
)
from app.services.decisiontrace import (
    WEIGHT_COMPLIANCE,
    WEIGHT_COST,
    WEIGHT_DELIVERY,
    WEIGHT_RISK,
    WEIGHT_WARRANTY,
    compute_project_scores,
)
from app.services.risk import compute_project_risks

router = APIRouter(tags=["review"])


def _require_project(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    return project


def _require_supplier(db: Session, supplier_id: uuid.UUID) -> Supplier:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Supplier {supplier_id} not found.",
        )
    return supplier


@router.get(
    "/projects/{project_id}/riskgraph",
    response_model=RiskGraphResponse,
)
def get_riskgraph(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> RiskGraphResponse:
    _require_project(db, project_id)
    payload = compute_project_risks(db, project_id)
    return RiskGraphResponse(
        project_id=project_id,
        suppliers=[s.as_dict() for s in payload.suppliers],
        project_warnings=payload.project_warnings,
    )


@router.get(
    "/projects/{project_id}/decisions/scores",
    response_model=ScoresResponse,
)
def get_scores(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> ScoresResponse:
    _require_project(db, project_id)
    risks = compute_project_risks(db, project_id)
    scores = compute_project_scores(db, project_id, risks)
    return ScoresResponse(
        project_id=project_id,
        cost_basis=scores.cost_basis,
        cost_basis_detail=scores.cost_basis_detail,
        suppliers=[s.as_dict() for s in scores.suppliers],
        weights={
            "cost": WEIGHT_COST,
            "compliance": WEIGHT_COMPLIANCE,
            "delivery": WEIGHT_DELIVERY,
            "warranty": WEIGHT_WARRANTY,
            "risk": WEIGHT_RISK,
        },
    )


@router.get(
    "/projects/{project_id}/reviews",
    response_model=ReviewListResponse,
)
def list_reviews(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> ReviewListResponse:
    _require_project(db, project_id)
    rows = db.scalars(
        select(Review).where(Review.project_id == project_id)
        .order_by(Review.updated_at.desc())
    ).all()
    return ReviewListResponse(
        project_id=project_id,
        reviews=[ReviewRead.model_validate(r) for r in rows],
    )


@router.post(
    "/projects/{project_id}/suppliers/{supplier_id}/review",
    response_model=ReviewCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {
            "model": ReviewCreateResponse,
            "description": "Superseded an existing decision for this (project, supplier).",
        },
        201: {
            "model": ReviewCreateResponse,
            "description": "First decision recorded for this (project, supplier).",
        },
    },
)
def submit_review(
    project_id: uuid.UUID,
    supplier_id: uuid.UUID,
    payload: ReviewCreate,
    response: Response,
    db: Session = Depends(get_db),
    session_user: SessionUser = Depends(require_session),
) -> ReviewCreateResponse:
    _require_project(db, project_id)
    _require_supplier(db, supplier_id)
    # Trust the authenticated session's username, never the client-supplied
    # 'reviewer' label. Phase-1 identity is a shared credential (see
    # schemas/review.py identity_warning). Writes stamp identity_verified=True
    # because a signed session validated — NOT because the individual
    # reviewer is uniquely identified.
    effective_reviewer = session_user.username
    effective_identity_verified = True

    # Serialise concurrent POST /review for the same (project, supplier).
    # hashtextextended is stable across sessions and bounded to a bigint.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"review:{project_id}:{supplier_id}"},
    )

    # Re-compute eligibility INSIDE the lock using the snapshot we are about
    # to persist. A later SpecCheck or override may change inputs, but what
    # we store matches what we read at write time.
    risks = compute_project_risks(db, project_id)
    this_supplier = next(
        (s for s in risks.suppliers if s.supplier_id == supplier_id), None,
    )
    if this_supplier is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Supplier {supplier_id} has no quotation data in project "
                f"{project_id}; nothing to review."
            ),
        )
    eligibility = this_supplier.eligibility
    status_now = eligibility["status"]

    if payload.decision == "approved" and status_now != "eligible":
        code = "ineligible_supplier" if status_now == "ineligible" else "pending_eligibility"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": code,
                "supplier_eligibility": eligibility,
                "message": (
                    f"Cannot approve supplier in '{status_now}' state. "
                    "Resolve the listed reasons first or record a different "
                    "decision (rejected / needs_more_info)."
                ),
            },
        )

    scores = compute_project_scores(db, project_id, risks)
    this_score = next(
        (s for s in scores.suppliers if s.supplier_id == supplier_id), None,
    )

    eligibility_snapshot = dict(eligibility)
    eligibility_snapshot["identity_verified"] = effective_identity_verified
    risks_snapshot = this_supplier.as_dict()["risks"]
    score_snapshot = this_score.as_dict() if this_score is not None else {}
    # Decimals in the score snapshot must survive JSONB serialisation.
    score_snapshot = _coerce_decimals(score_snapshot)

    try:
        existing = db.scalar(
            select(Review)
            .where(Review.project_id == project_id)
            .where(Review.supplier_id == supplier_id)
            .with_for_update()
        )
        supersedes = existing is not None

        if existing is None:
            row = Review(
                project_id=project_id,
                supplier_id=supplier_id,
                decision=payload.decision,
                reviewer=effective_reviewer,
                rationale=payload.rationale,
                notes=payload.notes,
                identity_verified=effective_identity_verified,
                eligibility_snapshot=eligibility_snapshot,
                score_snapshot=score_snapshot,
                risks_snapshot=risks_snapshot,
                superseded_snapshots=[],
            )
            db.add(row)
        else:
            superseded = list(existing.superseded_snapshots or [])
            superseded.append({
                "decision": existing.decision,
                "reviewer": existing.reviewer,
                "rationale": existing.rationale,
                "notes": existing.notes,
                "identity_verified": existing.identity_verified,
                "eligibility_snapshot": existing.eligibility_snapshot,
                "score_snapshot": existing.score_snapshot,
                "risks_snapshot": existing.risks_snapshot,
                "superseded_at": datetime.now(timezone.utc).isoformat(),
            })
            existing.decision = payload.decision
            existing.reviewer = effective_reviewer
            existing.rationale = payload.rationale
            existing.notes = payload.notes
            existing.identity_verified = effective_identity_verified
            existing.eligibility_snapshot = eligibility_snapshot
            existing.score_snapshot = score_snapshot
            existing.risks_snapshot = risks_snapshot
            existing.superseded_snapshots = superseded
            row = existing

        db.commit()
        db.refresh(row)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="review_write_failed",
        )

    if supersedes:
        response.status_code = status.HTTP_200_OK
    return ReviewCreateResponse(
        review=ReviewRead.model_validate(row),
        supersedes_previous_decision=supersedes,
    )


def _coerce_decimals(payload: Any) -> Any:
    """Convert Decimal values to strings for JSONB storage."""
    from decimal import Decimal

    if isinstance(payload, Decimal):
        return str(payload)
    if isinstance(payload, dict):
        return {k: _coerce_decimals(v) for k, v in payload.items()}
    if isinstance(payload, list):
        return [_coerce_decimals(x) for x in payload]
    return payload
