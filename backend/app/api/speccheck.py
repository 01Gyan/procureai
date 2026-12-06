"""SpecCheck routes — compliance comparison over BOQ ↔ quote item matches."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import SessionUser, require_session
from app.db.session import get_db
from app.models.compliance_check import ComplianceCheck
from app.models.project import Project
from app.schemas.review import (
    ComplianceOverrideCreate,
    ComplianceOverrideResponse,
    IDENTITY_VERIFIED,
)
from app.schemas.speccheck import (
    SPECCHECK_DISCLAIMER,
    ComplianceCheckListResult,
    ComplianceCheckRead,
    SpecCheckInput,
    SpecCheckResult,
)
from app.services.speccheck import run_speccheck

router = APIRouter(tags=["speccheck"])


# POST /projects/{id}/speccheck/run — moved to
# app/api/write_v2.py::run_project_speccheck_v2 (06E).
def run_project_speccheck(
    project_id: uuid.UUID,
    payload: SpecCheckInput | None = None,
    db: Session = Depends(get_db),
) -> SpecCheckResult:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )

    mode = payload.mode if payload is not None else "confirmed"
    try:
        outcome = run_speccheck(db, project_id, mode=mode)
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
            detail="speccheck_failed",
        )

    return SpecCheckResult(
        project_id=project_id,
        mode=mode,
        rows_created=outcome.rows_created,
        rows_updated=outcome.rows_updated,
        rows_preserved_reviewed=outcome.rows_preserved_reviewed,
        counts_by_result=outcome.counts_by_result,
        warnings=outcome.warnings,
    )


# GET /projects/{id}/compliance-checks — moved to
# app/api/read_v2.py::list_project_checks_v2 (Phase 3.6e-06D).
def list_project_checks(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> ComplianceCheckListResult:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    rows = db.scalars(
        select(ComplianceCheck)
        .where(ComplianceCheck.project_id == project_id)
        .order_by(ComplianceCheck.attribute)
    ).all()
    return ComplianceCheckListResult(
        project_id=project_id,
        checks=[ComplianceCheckRead.model_validate(r) for r in rows],
        disclaimer=SPECCHECK_DISCLAIMER,
    )


# POST /compliance-checks/{id}/override — moved to
# app/api/write_v2.py::override_compliance_check_v2 (06E).
def override_compliance_check(
    check_id: uuid.UUID,
    payload: ComplianceOverrideCreate,
    db: Session = Depends(get_db),
    session_user: SessionUser = Depends(require_session),
) -> ComplianceOverrideResponse:
    """Reviewer override of an automated compliance finding.

    The original ``result`` / ``reason`` / source refs are never mutated.
    Sending ``override_result=null`` clears a previous override.
    """
    row = db.get(ComplianceCheck, check_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"compliance_check {check_id} not found.",
        )
    try:
        row.override_result = payload.override_result
        row.override_reason = payload.override_reason
        # Reviewer identity comes from the authenticated session, not the body.
        row.reviewed_by = session_user.username
        row.reviewed_at = datetime.now(timezone.utc)
        # Distinguish "notes absent from the body" (preserve existing) from
        # "notes explicitly null" (clear) via Pydantic v2's model_fields_set.
        if "notes" in payload.model_fields_set:
            row.notes = payload.notes
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="override_write_failed",
        )
    return ComplianceOverrideResponse(
        id=row.id,
        project_id=row.project_id,
        attribute=row.attribute,
        result=row.result,
        override_result=row.override_result,
        effective_result=row.effective_result,
        override_reason=row.override_reason,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at,
        notes=row.notes,
        # Phase 1: a validated session implies identity_verified=True; that
        # does NOT mean the individual reviewer is uniquely identified.
        identity_verified=True,
    )
