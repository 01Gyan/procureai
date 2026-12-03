from __future__ import annotations

import uuid

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.project import Project, ProjectStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.schemas.bidlevel import BidLevelResponse
from app.schemas.document import DocumentSummary
from app.schemas.items import BoqItemRead, QuoteItemRead
from app.models.anomaly_flag import AnomalyFlag
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch
from app.models.review import Review
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.services.attribute_seed import (
    SeedValidationError,
    seed_project_attributes,
)
from app.services.bidlevel import compute_bidlevel
from app.storage import DocumentStore, get_document_store

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> Project:
    project = Project(
        name=payload.name,
        description=payload.description,
        status=(payload.status or ProjectStatus.DRAFT).value,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db)) -> list[Project]:
    rows = db.scalars(select(Project).order_by(Project.created_at.desc())).all()
    return list(rows)


@router.post(
    "/{project_id}/attributes/seed",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    responses={
        200: {"description": "Attributes seeded; returns BoqItem + QuoteItem update counts + any warnings."},
        400: {"description": "Attribute file validation failed — nothing was written."},
        404: {"description": "Project not found."},
    },
)
def seed_project_attributes_endpoint(
    project_id: uuid.UUID,
    boq_attributes: UploadFile = File(..., alias="boq_attributes"),
    datasheets: UploadFile = File(..., alias="datasheets"),
    quotation_document_id: uuid.UUID | None = Form(default=None),
    quote_item_ids: list[uuid.UUID] | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Populate every BoqItem.attributes + QuoteItem.attributes envelope for
    this project from two reviewer-provided JSON files. Transactional: a
    validation error (missing/duplicate/malformed BOQ entries) aborts the
    whole write.

    The endpoint deliberately exposes only structured outcomes, never raw
    paths or stack traces. Identity of the seeder service is unchanged —
    reuses :func:`seed_project_attributes` verbatim.
    """
    _require_project(db, project_id)

    # Write the two uploads to a session-lifetime temp directory. ``seed_project_attributes``
    # expects paths; copying to disk keeps it + its tests unchanged.
    import json as _json
    import tempfile

    def _read_json(up: UploadFile, label: str) -> tuple[Path, dict]:
        from pathlib import Path as _Path
        raw = up.file.read()
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"empty_upload:{label}",
            )
        try:
            parsed = _json.loads(raw)
        except _json.JSONDecodeError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"invalid_json:{label}",
            )
        if not isinstance(parsed, dict) or "entries" not in parsed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"missing_entries_key:{label}",
            )
        tmp = tempfile.NamedTemporaryFile(
            prefix=f"procureai_seed_{label}_",
            suffix=".json",
            delete=False,
            mode="wb",
        )
        tmp.write(raw)
        tmp.flush()
        tmp.close()
        return _Path(tmp.name), parsed

    boq_path, _ = _read_json(boq_attributes, "boq_attributes")
    try:
        quote_path, _ = _read_json(datasheets, "datasheets")
    except HTTPException:
        import os as _os
        _os.unlink(boq_path)
        raise

    try:
        try:
            outcome = seed_project_attributes(
                db, project_id, boq_path, quote_path,
                source_document_id=quotation_document_id,
                quote_item_ids=quote_item_ids,
            )
        except SeedValidationError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "seed_validation_failed", "errors": exc.errors},
            )
        except HTTPException:
            raise
        except Exception:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="seed_write_failed",
            )
        db.commit()
    finally:
        import os as _os
        _os.unlink(boq_path)
        _os.unlink(quote_path)

    return {
        "boq_updated": outcome.boq_updated,
        "quote_updated": outcome.quote_updated,
        "warnings": outcome.warnings,
    }


@router.put("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    project.name = payload.name
    project.description = payload.description
    project.status = payload.status.value
    db.commit()
    db.refresh(project)
    return project


# Child tables that would cascade-delete if we allowed an unguarded project delete.
# Count them all; refuse deletion if any row exists so we never silently drop
# documents, parsed items, matches, compliance checks, anomaly flags, or
# reviewer decisions. Archive (status=archived) is the retire-safely path.
_PROJECT_DEPENDENTS: tuple[tuple[str, type], ...] = (
    ("documents", Document),
    ("boq_items", BoqItem),
    ("quote_items", QuoteItem),
    ("item_matches", ItemMatch),
    ("compliance_checks", ComplianceCheck),
    ("anomaly_flags", AnomalyFlag),
    ("reviews", Review),
)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        204: {"description": "Project row deleted (no dependent data existed)."},
        404: {"description": "Project not found."},
        409: {"description": "Project has dependent data; archive instead or delete the data first."},
    },
)
def delete_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> None:
    from sqlalchemy import func

    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    counts: dict[str, int] = {}
    for label, model in _PROJECT_DEPENDENTS:
        n = db.scalar(
            select(func.count()).select_from(model).where(model.project_id == project_id)
        ) or 0
        if n:
            counts[label] = int(n)
    if counts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "project_has_dependent_data",
                "message": (
                    "Refusing to delete: cascading would silently drop the listed "
                    "records. Archive the project (status=archived) or remove its "
                    "documents/data first."
                ),
                "dependent_counts": counts,
            },
        )
    db.delete(project)
    db.commit()
    return None


@router.get(
    "/{project_id}/documents",
    response_model=list[DocumentSummary],
)
def list_project_documents(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> list[Document]:
    if db.get(Project, project_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    rows = db.scalars(
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.created_at.desc())
    ).all()
    return list(rows)


def _require_project(db: Session, project_id: uuid.UUID) -> None:
    if db.get(Project, project_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )


@router.get(
    "/{project_id}/boq-items",
    response_model=list[BoqItemRead],
)
def list_project_boq_items(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> list[BoqItem]:
    _require_project(db, project_id)
    rows = db.scalars(
        select(BoqItem)
        .where(BoqItem.project_id == project_id)
        .order_by(BoqItem.line_no)
    ).all()
    return list(rows)


@router.get(
    "/{project_id}/bidlevel",
    response_model=BidLevelResponse,
)
def get_project_bidlevel(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> BidLevelResponse:
    """Read-only commercial matrix. Reuses existing per-line commercial
    helpers and risk-based eligibility — never changes scoring, matching or
    approval logic.
    """
    _require_project(db, project_id)
    return compute_bidlevel(db, project_id)


@router.get(
    "/{project_id}/documents/{document_id}/content",
    tags=["documents"],
    responses={
        200: {"content": {"application/pdf": {}}, "description": "PDF bytes streamed inline."},
        404: {"description": "Document not found in this project."},
        410: {"description": "Stored file missing — V1 ephemeral storage reset."},
        415: {"description": "Document is not a PDF — inline preview unsupported."},
    },
)
def get_document_content(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> FileResponse:
    """Serve original PDF bytes for inline evidence viewing.

    Project-scoped: document must belong to the project in the path, else 404.
    Non-PDF documents return 415. Path traversal attempts return 404 (opaque).
    A document whose stored file vanished (V1 ephemeral-storage restart) returns
    410 ``file_missing_after_restart`` so the UI can prompt a re-upload rather
    than conflating it with a missing/wrong-project document.
    """
    doc = db.get(Document, document_id)
    if doc is None or doc.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found in project {project_id}.",
        )
    if not (doc.filename or "").lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="unsupported_media_type_for_inline_preview",
        )
    root = store.root.resolve()
    try:
        path = (store.root / doc.storage_ref).resolve()
    except (OSError, ValueError):
        # Resolve failure is treated as a path-traversal red flag, kept opaque.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found in project {project_id}.",
        )
    if not path.is_relative_to(root):
        # Opaque: do not confirm the storage_ref shape.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found in project {project_id}.",
        )
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="file_missing_after_restart",
        )
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=doc.filename,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/{project_id}/quote-items",
    response_model=list[QuoteItemRead],
)
def list_project_quote_items(
    project_id: uuid.UUID, db: Session = Depends(get_db),
) -> list[QuoteItemRead]:
    _require_project(db, project_id)
    rows = db.scalars(
        select(QuoteItem)
        .where(QuoteItem.project_id == project_id)
        .order_by(QuoteItem.line_no)
    ).all()
    supplier_ids = {r.supplier_id for r in rows if r.supplier_id is not None}
    names: dict[uuid.UUID, str] = {}
    if supplier_ids:
        names = {
            s.id: s.name
            for s in db.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids))).all()
        }
    # Stamp supplier_name onto each row before serialisation. SQLAlchemy objects
    # accept arbitrary attributes; Pydantic's from_attributes picks it up.
    out: list[QuoteItemRead] = []
    for r in rows:
        r.supplier_name = names.get(r.supplier_id) if r.supplier_id else None  # type: ignore[attr-defined]
        out.append(QuoteItemRead.model_validate(r))
    return out
