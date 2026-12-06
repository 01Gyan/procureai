"""Tenant-aware (V2) write endpoints — T31 MVP-3 Phase 3.6e Steps 05 + 06E.

Every mutation endpoint declares its own ``require_v2_tenant_scope(...)``
dependency with an endpoint-specific role allow-list and enforces tenant
ownership (opaque 404 on cross-tenant resource access) before delegating
to the existing V1 handler function (decorator stripped) — zero duplication
of business logic, advisory locks, idempotency guards, path-traversal
checks, or snapshot serialisation.

Step 05 (POSTs): create project, upload document, create supplier.
Step 06E (mutations on existing resources): project edit / delete /
attributes-seed; match suggest / confirm / reject; speccheck run and
compliance override; anomaly scan and flag review; supplier approval
review; document extract / parse-items / supplier-link / delete.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api import anomaly as _anomaly_mod
from app.api import documents as _documents_mod
from app.api import matches as _matches_mod
from app.api import projects as _projects_mod
from app.api import reviews as _reviews_mod
from app.api import speccheck as _speccheck_mod
from app.auth import SessionUser
from app.db.session import SessionLocal, get_db
from app.services.audit import emit_audit
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.anomaly_flag import AnomalyFlag
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.item_match import ItemMatch
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.project import Project, ProjectStatus
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.account import AccountOrganizationOut, OrganizationRenameIn
from app.schemas.anomaly import AnomalyFlagRead, AnomalyReviewInput, AnomalyScanInput, AnomalyScanResult
from app.schemas.document import DocumentExtractResult, DocumentRead, LinkSupplierInput, LinkSupplierResult
from app.schemas.matching import ItemMatchRead, MatchListResult, ReviewMatchInput, SuggestMatchesInput, SuggestMatchesResult
from app.schemas.parsing import ParseItemsResult
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.schemas.review import (
    ComplianceOverrideCreate,
    ComplianceOverrideResponse,
    ReviewCreate,
    ReviewCreateResponse,
)
from app.schemas.speccheck import SpecCheckInput, SpecCheckResult
from app.schemas.supplier import SupplierCreate, SupplierRead
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.storage import DocumentStore, DocumentStorageError, get_document_store

# Buyer write roles: project creation / editing, document upload / edit,
# vendor master record authoring, matching + scanning (procurement work).
# buyer_approver is approval-only (not a content creator).
_BUYER_WRITES = [
    MembershipRole.BUYER_OWNER_ADMIN,
    MembershipRole.PROCUREMENT_OFFICER,
]
# Buyer reviewer roles: human decision steps that admit the approver role
# on top of day-to-day operators (match confirm/reject, compliance override,
# anomaly flag review, supplier approval).
_BUYER_REVIEWERS = [
    MembershipRole.BUYER_OWNER_ADMIN,
    MembershipRole.PROCUREMENT_OFFICER,
    MembershipRole.BUYER_APPROVER,
]
# Only the buyer org's owner-admin may rename the organization — an
# account-level setting, not day-to-day procurement work.
_BUYER_ORG_ADMIN = [MembershipRole.BUYER_OWNER_ADMIN]

router = APIRouter()


# ---- tenant-ownership helpers (06E) --------------------------------------


def _require_project_in_tenant(
    db: Session, project_id: uuid.UUID, tenant: TenantContext,
) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    return project


def _require_match_in_tenant(
    db: Session, match_id: uuid.UUID, tenant: TenantContext,
) -> ItemMatch:
    m = db.get(ItemMatch, match_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )
    project = db.get(Project, m.project_id)
    if project is None or project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )
    return m


def _require_flag_in_tenant(
    db: Session, flag_id: uuid.UUID, tenant: TenantContext,
) -> AnomalyFlag:
    f = db.get(AnomalyFlag, flag_id)
    if f is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anomaly flag {flag_id} not found.",
        )
    project = db.get(Project, f.project_id)
    if project is None or project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anomaly flag {flag_id} not found.",
        )
    return f


def _require_check_in_tenant(
    db: Session, check_id: uuid.UUID, tenant: TenantContext,
) -> ComplianceCheck:
    c = db.get(ComplianceCheck, check_id)
    if c is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"compliance_check {check_id} not found.",
        )
    project = db.get(Project, c.project_id)
    if project is None or project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"compliance_check {check_id} not found.",
        )
    return c


def _require_doc_in_tenant(
    db: Session, document_id: uuid.UUID, tenant: TenantContext,
) -> Document:
    doc = db.get(Document, document_id)
    # organization_id is stamped at V2 upload time (Phase 05). Pre-stamping
    # legacy rows carry NULL and are opaque-404 to every tenant — the same
    # isolation stance as 06C/06D project reads.
    if doc is None or doc.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found.",
        )
    return doc


def _synthetic_session_user(db: Session, tenant: TenantContext) -> SessionUser:
    """Build the SessionUser shape the delegated V1 handlers expect.

    Only ``.username`` is read by the reviewer handlers (``submit_review``,
    ``override_compliance_check``) — stamped on persisted rows as
    ``reviewed_by``. Under V2 the authoritative identity is the user's
    email; everything else on this shim is for type compatibility.
    """
    user = db.get(User, tenant.user_id)
    # The tenant dep already confirmed the user exists + is active, so this
    # is defence-in-depth only.
    email = user.email if user is not None else str(tenant.user_id)
    return SessionUser(
        username=email,
        nonce="v2-tenant",
        issued_at=0,
        user_id=tenant.user_id,
        current_org_id=tenant.organization_id,
        role=tenant.role,
        legacy_mode=False,
    )


@router.post(
    "/projects",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    tags=["projects"],
)
def create_project_v2(
    payload: ProjectCreate,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> Project:
    """Create a project owned by the caller's buyer tenant.

    ``organization_id`` is stamped from ``TenantContext`` — not from the
    payload; the schema (``ProjectCreate``) does not accept it either.

    Audit (3.6f-06): one ``project.created`` event is added to the same
    session before commit, so the business row and the audit row land
    atomically.
    """
    project = Project(
        name=payload.name,
        description=payload.description,
        status=(payload.status or ProjectStatus.DRAFT).value,
        organization_id=tenant.organization_id,
    )
    db.add(project)
    db.flush()  # populate project.id for the audit entity_id
    emit_audit(
        db, tenant=tenant,
        action="project.created",
        entity_type="project",
        entity_id=project.id,
        metadata={"name": project.name, "status": project.status},
        request_id=getattr(request.state, "request_id", None),
    )
    db.commit()
    db.refresh(project)
    return project


@router.post(
    "/documents",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
    tags=["documents"],
)
def upload_document_v2(
    request: Request,
    project_id: uuid.UUID = Form(...),
    type: DocumentType = Form(...),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(
        require_v2_tenant_scope(roles=_BUYER_WRITES)
    ),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> Document:
    """Upload a document into a project the caller's tenant owns.

    * ``document.organization_id`` = parent project's org (invariant).
    * ``document.uploader_organization_id`` = caller's tenant org.

    Cross-tenant guard: a buyer tenant may only upload into a project
    whose ``organization_id`` matches its own. Supplier-side uploads are
    not yet wired (supplier↔project link column is out of scope for this
    step); the allow-list restricts callers to buyer roles.
    """
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    # Cross-tenant guard: NULL organization_id on a legacy pre-stamping
    # project also fails this check — the V2 upload path cannot land a
    # stamped document on an unstamped project without violating the
    # invariant ``document.organization_id == project.organization_id``.
    if project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="forbidden",
        )
    try:
        stored = store.save(file)
    except DocumentStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    document = Document(
        project_id=project_id,
        type=type.value,
        filename=stored.original_filename,
        storage_ref=stored.storage_ref,
        parse_status=DocumentParseStatus.PENDING.value,
        organization_id=project.organization_id,
        uploader_organization_id=tenant.organization_id,
    )
    db.add(document)
    db.flush()  # populate document.id for the audit entity_id
    # Audit (3.6f-06): emit before commit so both rows land atomically.
    # storage_ref is blocklisted by the emitter; file bytes are never
    # included. If emit raises the DB rolls back but the saved file
    # remains on disk — a pre-existing orphan-on-DB-failure gap (same
    # as if db.commit() itself were to fail).
    emit_audit(
        db, tenant=tenant,
        action="document.uploaded",
        entity_type="document",
        entity_id=document.id,
        metadata={"filename": document.filename, "kind": type.value},
        request_id=getattr(request.state, "request_id", None),
    )
    db.commit()
    db.refresh(document)
    return document


@router.post(
    "/suppliers",
    response_model=SupplierRead,
    status_code=status.HTTP_201_CREATED,
    tags=["suppliers"],
)
def create_supplier_v2(
    payload: SupplierCreate,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> Supplier:
    """Record a vendor master entry owned by the caller's buyer tenant
    (approved A8 design).

    ``supplier.organization_id`` is the buyer tenant that authored this
    vendor master row — it is NOT the supplier's own identity. A future
    step will add a separate link column to a supplier organization
    where one exists on the platform.

    Audit (3.6f-06): one ``supplier.created`` event is added to the same
    session before commit, so the business row and the audit row land
    atomically. The unique-name IntegrityError catch moved from commit
    to flush so emit runs only on a successful business write.

    shortcut: ``uq_supplier_name`` is still a GLOBAL unique constraint —
    two buyers cannot each record a vendor named "ACME Corp" today.
    Resolving this needs a schema change to ``UNIQUE(organization_id,
    name)``; tracked for Phase 3.6e Step 5+ (no migration in this step).
    """
    supplier = Supplier(
        name=payload.name,
        contact=payload.contact,
        organization_id=tenant.organization_id,
    )
    db.add(supplier)
    try:
        db.flush()  # triggers uq_supplier_name constraint early
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Supplier with name '{payload.name}' already exists.",
        )
    emit_audit(
        db, tenant=tenant,
        action="supplier.created",
        entity_type="supplier",
        entity_id=supplier.id,
        metadata={"name": supplier.name},
        request_id=getattr(request.state, "request_id", None),
    )
    db.commit()
    db.refresh(supplier)
    return supplier


# ---- 06E: project edit / delete / attributes-seed ------------------------


@router.put("/projects/{project_id}", response_model=ProjectRead, tags=["projects"])
def update_project_v2(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> Project:
    # Audit (3.6f-06): emit before the delegated handler — its single
    # db.commit() will flush both the audit row and the business update
    # atomically. If emit raises the delegate never runs → no commit →
    # rollback on session close.
    _require_project_in_tenant(db, project_id, tenant)
    emit_audit(
        db, tenant=tenant,
        action="project.updated",
        entity_type="project",
        entity_id=project_id,
        metadata={"name": payload.name, "status": payload.status.value},
        request_id=getattr(request.state, "request_id", None),
    )
    return _projects_mod.update_project(project_id, payload, db)


@router.delete(
    "/projects/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["projects"],
    responses={
        204: {"description": "Project row deleted (no dependent data existed)."},
        404: {"description": "Project not found."},
        409: {"description": "Project has dependent data; archive instead or delete the data first."},
    },
)
def delete_project_v2(
    project_id: uuid.UUID,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> None:
    # Audit (3.6f-06): capture name/status from the row BEFORE the
    # delegate deletes it; emit before the delete so the delegate's
    # single db.commit() lands both rows atomically. If dependents
    # block the delete (409) the delegate raises before commit, and
    # the pending audit row is discarded on session close
    # (autoflush=False — it never reached the DB).
    project = _require_project_in_tenant(db, project_id, tenant)
    emit_audit(
        db, tenant=tenant,
        action="project.deleted",
        entity_type="project",
        entity_id=project_id,
        metadata={"name": project.name, "status": project.status},
        request_id=getattr(request.state, "request_id", None),
    )
    return _projects_mod.delete_project(project_id, db)


@router.post(
    "/projects/{project_id}/attributes/seed",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    tags=["projects"],
)
def seed_project_attributes_v2(
    project_id: uuid.UUID,
    request: Request,
    boq_attributes: UploadFile = File(..., alias="boq_attributes"),
    datasheets: UploadFile = File(..., alias="datasheets"),
    quotation_document_id: uuid.UUID | None = Form(default=None),
    quote_item_ids: list[uuid.UUID] | None = Form(default=None),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _require_project_in_tenant(db, project_id, tenant)
    emit_audit(
        db, tenant=tenant, action="project.attributes_seeded",
        entity_type="project", entity_id=project_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _projects_mod.seed_project_attributes_endpoint(
        project_id, boq_attributes, datasheets,
        quotation_document_id, quote_item_ids, db,
    )


# ---- 06E: matches suggest / confirm / reject -----------------------------


@router.post(
    "/projects/{project_id}/matches/suggest",
    response_model=SuggestMatchesResult,
    tags=["matches"],
)
def suggest_project_matches_v2(
    project_id: uuid.UUID,
    request: Request,
    payload: SuggestMatchesInput | None = None,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> SuggestMatchesResult:
    _require_project_in_tenant(db, project_id, tenant)
    emit_audit(
        db, tenant=tenant, action="project.matches_suggested",
        entity_type="project", entity_id=project_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _matches_mod.suggest_project_matches(project_id, payload, db)


@router.post(
    "/matches/{match_id}/confirm",
    response_model=ItemMatchRead,
    tags=["matches"],
    responses={
        409: {"description": "Unit mismatch requires acknowledgement."},
    },
)
def confirm_match_v2(
    match_id: uuid.UUID,
    payload: ReviewMatchInput,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_REVIEWERS)),
    db: Session = Depends(get_db),
) -> ItemMatchRead:
    _require_match_in_tenant(db, match_id, tenant)
    emit_audit(
        db, tenant=tenant, action="match.confirmed",
        entity_type="match", entity_id=match_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _matches_mod.confirm_match(match_id, payload, db)


@router.post("/matches/{match_id}/reject", response_model=ItemMatchRead, tags=["matches"])
def reject_match_v2(
    match_id: uuid.UUID,
    payload: ReviewMatchInput,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_REVIEWERS)),
    db: Session = Depends(get_db),
) -> ItemMatchRead:
    _require_match_in_tenant(db, match_id, tenant)
    emit_audit(
        db, tenant=tenant, action="match.rejected",
        entity_type="match", entity_id=match_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _matches_mod.reject_match(match_id, payload, db)


# ---- 06E: speccheck run / compliance override ----------------------------


@router.post(
    "/projects/{project_id}/speccheck/run",
    response_model=SpecCheckResult,
    tags=["speccheck"],
)
def run_project_speccheck_v2(
    project_id: uuid.UUID,
    request: Request,
    payload: SpecCheckInput | None = None,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> SpecCheckResult:
    _require_project_in_tenant(db, project_id, tenant)
    # Record the run so Evaluation Summary can report COMPLETED independently
    # of ComplianceCheck row count (zero rows is still a valid completed run).
    return _record_evaluation_run(
        project_id, tenant,
        agent="speccheck",
        action="project.speccheck_ran",
        request_id=getattr(request.state, "request_id", None),
        run=lambda: _speccheck_mod.run_project_speccheck(project_id, payload, db),
    )


_log = logging.getLogger(__name__)


def _record_evaluation_run(
    project_id: uuid.UUID,
    tenant: TenantContext,
    *,
    agent: str,
    action: str,
    request_id: str | None,
    run,
):
    """Invoke ``run`` and durably persist an ``AgentRun`` row for the attempt.

    AgentRun + audit are written through a dedicated :func:`SessionLocal`
    session, so they do NOT share the request's SQLAlchemy session with
    the evaluation service. This matters in production: both
    :func:`app.api.speccheck.run_project_speccheck` and
    :func:`app.api.anomaly.run_project_anomaly_scan` call ``db.commit()``
    on success and ``db.rollback()`` on exception against the shared
    request session. A shared row would either be rolled away on failure
    or stranded in ``running`` on success (because FastAPI's ``get_db``
    neither commits nor rolls back after the service's commit). The
    dedicated session commits in its own small transaction per state
    transition, independent of what the service does to its session.

    Three transactions per invocation:
      1) insert ``AgentRun(status=running)`` + one audit event,
      2) run the service against the request's own session,
      3) update the row to ``completed`` on success, or ``failed`` with
         ``error_code`` on exception, then re-raise so FastAPI returns
         the same HTTP response the service was already going to return.

    ``error_code`` preserves ``HTTPException.detail`` when the service
    converts the underlying error (current behaviour: ``"speccheck_failed"``,
    ``"anomaly_scan_failed"``, or a ``ValueError`` string); otherwise it
    records the exception class name.
    """
    from datetime import datetime, timezone

    run_id = uuid.uuid4()

    # (1) Durable attempt record — own session, own transaction.
    with SessionLocal() as rec:
        rec.add(AgentRun(
            id=run_id,
            organization_id=tenant.organization_id,
            project_id=project_id,
            agent=agent,
            agent_version="1",
            status=AgentRunStatus.RUNNING.value,
            mode="sync",
            requested_role=tenant.role,
            input_params={},
        ))
        emit_audit(
            rec, tenant=tenant, action=action,
            entity_type="project", entity_id=project_id,
            metadata={},
            request_id=request_id,
        )
        rec.commit()

    # (2) Hand control to the service against the request's own session.
    try:
        result = run()
    except Exception as exc:
        # Prefer the HTTP detail if the service already shaped one (keeps the
        # same signal the user previously saw on the wire).
        if isinstance(exc, HTTPException) and isinstance(exc.detail, str):
            error_code = exc.detail[:64]
        else:
            error_code = exc.__class__.__name__[:64]
        # The evaluation exception is the real signal. Persisting FAILED is
        # best-effort: if its own session/commit fails we log that separately
        # and still re-raise the ORIGINAL exception, so the caller gets the
        # same API response and the bookkeeping error never masks it. (If this
        # persist fails the row may stay RUNNING — that is logged, not hidden,
        # and never silently claimed as FAILED.)
        try:
            with SessionLocal() as rec:
                row = rec.get(AgentRun, run_id)
                row.status = AgentRunStatus.FAILED.value
                row.error_code = error_code
                row.finished_at = datetime.now(timezone.utc)
                rec.commit()
        except Exception:
            _log.exception(
                "AgentRun FAILED-state persistence failed for run_id=%s agent=%s; "
                "row may remain RUNNING. Re-raising the original evaluation error.",
                run_id, agent,
            )
        raise

    # (3) Mark completed in its own transaction. The evaluation already
    # committed its own rows, so a persistence failure here must be surfaced
    # explicitly — we must not report a completed status we did not record,
    # nor invent a success. The genuine evaluation outcome is untouched.
    try:
        with SessionLocal() as rec:
            row = rec.get(AgentRun, run_id)
            row.status = AgentRunStatus.COMPLETED.value
            row.finished_at = datetime.now(timezone.utc)
            rec.commit()
    except Exception as exc:
        _log.exception(
            "AgentRun COMPLETED-state persistence failed for run_id=%s agent=%s "
            "after the evaluation itself succeeded.",
            run_id, agent,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="evaluation_status_persist_failed",
        ) from exc
    return result


@router.post(
    "/compliance-checks/{check_id}/override",
    response_model=ComplianceOverrideResponse,
    tags=["speccheck"],
)
def override_compliance_check_v2(
    check_id: uuid.UUID,
    payload: ComplianceOverrideCreate,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_REVIEWERS)),
    db: Session = Depends(get_db),
) -> ComplianceOverrideResponse:
    _require_check_in_tenant(db, check_id, tenant)
    emit_audit(
        db, tenant=tenant, action="compliance_check.overridden",
        entity_type="compliance_check", entity_id=check_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    session_user = _synthetic_session_user(db, tenant)
    return _speccheck_mod.override_compliance_check(check_id, payload, db, session_user)


# ---- 06E: anomaly scan / flag review -------------------------------------


@router.post(
    "/projects/{project_id}/anomalies/scan",
    response_model=AnomalyScanResult,
    tags=["anomaly"],
)
def run_project_anomaly_scan_v2(
    project_id: uuid.UUID,
    request: Request,
    payload: AnomalyScanInput | None = None,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> AnomalyScanResult:
    _require_project_in_tenant(db, project_id, tenant)
    return _record_evaluation_run(
        project_id, tenant,
        agent="price_anomaly",
        action="project.anomaly_scan_ran",
        request_id=getattr(request.state, "request_id", None),
        run=lambda: _anomaly_mod.run_project_anomaly_scan(project_id, payload, db),
    )


@router.post(
    "/anomalies/{flag_id}/review",
    response_model=AnomalyFlagRead,
    tags=["anomaly"],
)
def review_flag_v2(
    flag_id: uuid.UUID,
    payload: AnomalyReviewInput,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_REVIEWERS)),
    db: Session = Depends(get_db),
) -> AnomalyFlagRead:
    _require_flag_in_tenant(db, flag_id, tenant)
    emit_audit(
        db, tenant=tenant, action="anomaly_flag.reviewed",
        entity_type="anomaly_flag", entity_id=flag_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _anomaly_mod.review_flag(flag_id, payload, db)


# ---- 06E: supplier approval review ---------------------------------------


@router.post(
    "/projects/{project_id}/suppliers/{supplier_id}/review",
    response_model=ReviewCreateResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["review"],
    responses={
        200: {"model": ReviewCreateResponse, "description": "Superseded existing decision."},
        201: {"model": ReviewCreateResponse, "description": "First decision recorded."},
    },
)
def submit_review_v2(
    project_id: uuid.UUID,
    supplier_id: uuid.UUID,
    payload: ReviewCreate,
    response: Response,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_REVIEWERS)),
    db: Session = Depends(get_db),
) -> ReviewCreateResponse:
    _require_project_in_tenant(db, project_id, tenant)
    # Supplier must also belong to this tenant — a buyer reviewing on a
    # vendor master row from another tenant is cross-tenant leakage.
    supplier = db.get(Supplier, supplier_id)
    if supplier is None or supplier.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Supplier {supplier_id} not found.",
        )
    emit_audit(
        db, tenant=tenant, action="review.submitted",
        entity_type="supplier", entity_id=supplier_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    session_user = _synthetic_session_user(db, tenant)
    return _reviews_mod.submit_review(
        project_id, supplier_id, payload, response, db, session_user,
    )


# ---- 06E: document mutations ---------------------------------------------


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["documents"],
)
def delete_document_v2(
    document_id: uuid.UUID,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> None:
    # Audit (3.6f-06): capture filename/type BEFORE delegate deletes
    # the row; emit before the delegate call so its single db.commit()
    # lands both rows atomically. Physical-file unlink runs AFTER commit
    # (pre-existing order from documents.py:379), so an emit failure or
    # a DB-commit failure both roll back and leave the file intact.
    doc = _require_doc_in_tenant(db, document_id, tenant)
    emit_audit(
        db, tenant=tenant,
        action="document.deleted",
        entity_type="document",
        entity_id=document_id,
        metadata={"filename": doc.filename, "kind": doc.type},
        request_id=getattr(request.state, "request_id", None),
    )
    return _documents_mod.delete_document(document_id, db, store)


@router.post(
    "/documents/{document_id}/extract",
    response_model=DocumentExtractResult,
    tags=["documents"],
)
def extract_document_v2(
    document_id: uuid.UUID,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> DocumentExtractResult:
    _require_doc_in_tenant(db, document_id, tenant)
    emit_audit(
        db, tenant=tenant, action="document.extracted",
        entity_type="document", entity_id=document_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _documents_mod.extract_document(document_id, db, store)


@router.post(
    "/documents/{document_id}/parse-items",
    response_model=ParseItemsResult,
    tags=["documents"],
)
def parse_document_items_v2(
    document_id: uuid.UUID,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> ParseItemsResult:
    _require_doc_in_tenant(db, document_id, tenant)
    emit_audit(
        db, tenant=tenant, action="document.items_parsed",
        entity_type="document", entity_id=document_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _documents_mod.parse_document_items(document_id, db, store)


@router.post(
    "/documents/{document_id}/supplier",
    response_model=LinkSupplierResult,
    tags=["documents"],
    responses={
        200: {"description": "Supplier linked to the document's quote items."},
        400: {"description": "Supplier not found, or document is not a quotation/RFQ."},
        404: {"description": "Document not found."},
        409: {"description": "Document has no parsed quote items to link."},
    },
)
def link_document_supplier_v2(
    document_id: uuid.UUID,
    payload: LinkSupplierInput,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_WRITES)),
    db: Session = Depends(get_db),
) -> LinkSupplierResult:
    _require_doc_in_tenant(db, document_id, tenant)
    # Supplier must also be buyer-owned by the caller's tenant (A8 vendor
    # master is buyer-scoped).
    supplier = db.get(Supplier, payload.supplier_id)
    if supplier is None or supplier.organization_id != tenant.organization_id:
        # Preserve the 400/unknown_supplier shape the UI relies on rather
        # than switching it to a cross-tenant 404.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "unknown_supplier",
                "message": (
                    f"Supplier {payload.supplier_id} does not exist. Create "
                    "the supplier via POST /suppliers first, or pick an "
                    "existing one."
                ),
                "supplier_id": str(payload.supplier_id),
            },
        )
    emit_audit(
        db, tenant=tenant, action="document.supplier_linked",
        entity_type="document", entity_id=document_id, metadata={},
        request_id=getattr(request.state, "request_id", None),
    )
    return _documents_mod.link_document_supplier(document_id, payload, db)


# ---- Account: buyer self-rename of own organization ----------------------


@router.patch("/account/organization", response_model=AccountOrganizationOut, tags=["account"])
def rename_own_organization(
    payload: OrganizationRenameIn,
    request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_ORG_ADMIN)),
    db: Session = Depends(get_db),
) -> AccountOrganizationOut:
    """Rename the caller's OWN buyer organization. Owner-admin only; the org
    id comes from the signed session, so no cross-tenant rename is possible.
    Only the name changes — kind, status and created_at are preserved. Mirrors
    the admin ``organization.renamed`` audit event (before/after names)."""
    org = db.get(Organization, tenant.organization_id)
    if org is None or org.kind != OrganizationKind.BUYER.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    name = payload.name.strip()
    if not name or len(name) > 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid_name",
        )
    before, org.name = org.name, name
    emit_audit(
        db, tenant=tenant, action="organization.renamed",
        entity_type="organization", entity_id=org.id,
        metadata={"before": before, "after": name},
        request_id=getattr(request.state, "request_id", None),
    )
    db.commit()
    db.refresh(org)
    members = db.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == org.id)
    ) or 0
    return AccountOrganizationOut(
        name=org.name, kind=org.kind, status=org.status, created_at=org.created_at,
        member_count=members, can_edit=True,
    )
