"""Super Admin — read-only view of projects across every Buyer organisation.

Every endpoint is Super Admin only (``require_platform_super_admin``; the
router is also mounted behind ``require_platform_admin``). Admin
(``support_coordination_admin``) gets 403 — it does not inherit cross-tenant
project visibility. Buyer and Supplier sessions never reach this router.

Nothing here writes. Supplier pricing (unit prices, totals) and document
contents are deliberately NOT returned: the platform view shows what exists
and its review state, not suppliers' commercial terms. The project "owner" is
the actor of the ``project.created`` audit event — projects created before
audit wiring show ``None`` (not recorded), never a guess.
"""

from __future__ import annotations

from datetime import datetime
from math import ceil
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.auth import SessionUser
from app.db.session import get_db
from app.models.anomaly_flag import AnomalyFlag
from app.models.audit_event import AuditEvent
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document
from app.models.item_match import ItemMatch
from app.models.organization import Organization
from app.models.project import Project, ProjectStatus
from app.models.quote_item import QuoteItem
from app.models.review import Review
from app.models.supplier import Supplier
from app.models.user import User
from app.security.admin_auth import require_platform_super_admin

router = APIRouter(prefix="/admin/projects", tags=["admin-platform"])

_STATUSES = {s.value for s in ProjectStatus}


def _owners(db: Session, project_ids: list[UUID]) -> dict[UUID, str | None]:
    if not project_ids:
        return {}
    rows = db.execute(
        select(AuditEvent.entity_id, User.email)
        .join(User, User.id == AuditEvent.actor_user_id, isouter=True)
        .where(AuditEvent.action == "project.created", AuditEvent.entity_id.in_(project_ids))
        .order_by(AuditEvent.occurred_at)
    ).all()
    out: dict[UUID, str | None] = {}
    for pid, email in rows:
        out.setdefault(pid, email)  # earliest creation event wins
    return out


def _counts(db: Session, model: Any, project_ids: list[UUID]) -> dict[UUID, int]:
    if not project_ids:
        return {}
    return dict(db.execute(
        select(model.project_id, func.count()).where(model.project_id.in_(project_ids)).group_by(model.project_id)
    ).all())


# ---------------------------------------------------------------- list
class ProjectRow(BaseModel):
    id: UUID
    name: str
    status: str
    organization_id: UUID
    organization_name: str
    owner_email: str | None
    created_at: datetime
    updated_at: datetime
    boq_items: int
    documents: int


class ProjectList(BaseModel):
    items: list[ProjectRow]
    total: int
    page: int
    page_size: int
    total_pages: int
    by_status: dict[str, int]  # same search/organisation filter, any status


@router.get("", response_model=ProjectList)
def list_all_projects(
    q: str | None = Query(None, max_length=200),
    organization_id: UUID | None = Query(None),
    status_: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    _actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> ProjectList:
    if status_ is not None and status_ not in _STATUSES:
        raise HTTPException(status_code=422, detail="invalid_status")
    base = select(Project, Organization.name).join(Organization, Organization.id == Project.organization_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        base = base.where(or_(Project.name.ilike(like), Organization.name.ilike(like)))
    if organization_id is not None:
        base = base.where(Project.organization_id == organization_id)

    by_status = _status_counts(db, base)

    filtered = base.where(Project.status == status_) if status_ else base
    total = db.scalar(select(func.count()).select_from(filtered.subquery())) or 0
    rows = db.execute(filtered.order_by(Project.created_at.desc(), Project.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    ids = [p.id for p, _ in rows]
    owners, boq, docs = _owners(db, ids), _counts(db, BoqItem, ids), _counts(db, Document, ids)
    items = [ProjectRow(id=p.id, name=p.name, status=p.status, organization_id=p.organization_id,
                        organization_name=org, owner_email=owners.get(p.id), created_at=p.created_at,
                        updated_at=p.updated_at, boq_items=boq.get(p.id, 0), documents=docs.get(p.id, 0))
             for p, org in rows]
    return ProjectList(items=items, total=total, page=page, page_size=page_size,
                       total_pages=ceil(total / page_size) if total else 0, by_status=by_status)


def _status_counts(db: Session, base: Any) -> dict[str, int]:
    sub = base.subquery()
    return {s: n for s, n in db.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all()}


# ---------------------------------------------------------------- detail
class DocumentMeta(BaseModel):
    id: UUID
    filename: str
    type: str
    parse_status: str
    uploader_organization_name: str | None
    created_at: datetime


class BoqLine(BaseModel):
    line_no: int
    item_code: str | None
    description: str | None
    quantity: str | None
    unit: str | None


class QuotationSummary(BaseModel):
    supplier_name: str | None
    lines: int
    documents: list[str]


class OverrideRow(BaseModel):
    attribute: str
    result: str
    override_result: str | None
    override_reason: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None


class FlagRow(BaseModel):
    method: str
    score: float | None
    status: str
    reason: str | None


class ReviewRow(BaseModel):
    supplier_name: str | None
    decision: str
    reviewer: str | None
    notes: str | None
    created_at: datetime


class AuditRow(BaseModel):
    occurred_at: datetime
    action: str
    entity_type: str
    actor_email: str | None
    actor_role: str | None


class ProjectDetail(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: str
    organization_id: UUID
    organization_name: str
    owner_email: str | None
    created_at: datetime
    updated_at: datetime
    counts: dict[str, int]
    boq: list[BoqLine]
    boq_truncated: bool
    documents: list[DocumentMeta]
    quotations: list[QuotationSummary]
    compliance_by_result: dict[str, int]
    compliance_overrides: list[OverrideRow]
    anomaly_by_status: dict[str, int]
    anomaly_flags: list[FlagRow]
    reviews: list[ReviewRow]
    audit: list[AuditRow]
    specialist_runs: dict[str, Any]


_BOQ_LIMIT = 200


@router.get("/{project_id}", response_model=ProjectDetail)
def project_detail(
    project_id: UUID,
    _actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> ProjectDetail:
    row = db.execute(select(Project, Organization.name).join(Organization, Organization.id == Project.organization_id)
                     .where(Project.id == project_id)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="project_not_found")
    p, org_name = row
    pid = p.id

    def count(model: Any) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.project_id == pid)) or 0

    counts = {"boq_items": count(BoqItem), "quote_items": count(QuoteItem), "documents": count(Document),
              "matches": count(ItemMatch), "compliance_checks": count(ComplianceCheck),
              "anomaly_flags": count(AnomalyFlag), "reviews": count(Review)}

    boq = [BoqLine(line_no=b.line_no, item_code=b.item_code, description=b.description,
                   quantity=str(b.quantity) if b.quantity is not None else None, unit=b.unit)
           for b in db.scalars(select(BoqItem).where(BoqItem.project_id == pid)
                               .order_by(BoqItem.line_no).limit(_BOQ_LIMIT)).all()]

    uploader = Organization.__table__.alias("uploader")
    docs = [DocumentMeta(id=d.id, filename=d.filename, type=d.type, parse_status=d.parse_status,
                         uploader_organization_name=up, created_at=d.created_at)
            for d, up in db.execute(select(Document, uploader.c.name)
                                    .join(uploader, uploader.c.id == Document.uploader_organization_id, isouter=True)
                                    .where(Document.project_id == pid).order_by(Document.created_at)).all()]
    doc_names = {d.id: d.filename for d in docs}

    quotations: dict[Any, QuotationSummary] = {}
    for sup_name, doc_id, n in db.execute(
        select(Supplier.name, QuoteItem.source_document_id, func.count())
        .join(Supplier, Supplier.id == QuoteItem.supplier_id, isouter=True)
        .where(QuoteItem.project_id == pid).group_by(Supplier.name, QuoteItem.source_document_id)
    ).all():
        qs = quotations.setdefault(sup_name, QuotationSummary(supplier_name=sup_name, lines=0, documents=[]))
        qs.lines += n
        if doc_id in doc_names and doc_names[doc_id] not in qs.documents:
            qs.documents.append(doc_names[doc_id])

    checks = db.scalars(select(ComplianceCheck).where(ComplianceCheck.project_id == pid)).all()
    by_result: dict[str, int] = {}
    for c in checks:
        by_result[c.effective_result] = by_result.get(c.effective_result, 0) + 1
    overrides = [OverrideRow(attribute=c.attribute, result=c.result, override_result=c.override_result,
                             override_reason=c.override_reason, reviewed_by=c.reviewed_by, reviewed_at=c.reviewed_at)
                 for c in checks if c.override_result is not None]

    flags = db.scalars(select(AnomalyFlag).where(AnomalyFlag.project_id == pid)
                       .order_by(AnomalyFlag.created_at.desc())).all()
    anomaly_by_status: dict[str, int] = {}
    for f in flags:
        anomaly_by_status[f.status] = anomaly_by_status.get(f.status, 0) + 1

    reviews = [ReviewRow(supplier_name=s, decision=r.decision, reviewer=r.reviewer, notes=r.notes,
                         created_at=r.created_at)
               for r, s in db.execute(select(Review, Supplier.name)
                                      .join(Supplier, Supplier.id == Review.supplier_id, isouter=True)
                                      .where(Review.project_id == pid).order_by(Review.created_at.desc())).all()]

    # Audit trail: events on the project itself and on its documents / checks / flags / matches.
    related = select(Document.id).where(Document.project_id == pid).union_all(
        select(ComplianceCheck.id).where(ComplianceCheck.project_id == pid),
        select(AnomalyFlag.id).where(AnomalyFlag.project_id == pid),
        select(ItemMatch.id).where(ItemMatch.project_id == pid),
    )
    audit = [AuditRow(occurred_at=e.occurred_at, action=e.action, entity_type=e.entity_type, actor_email=email,
                      actor_role=e.actor_role)
             for e, email in db.execute(
                 select(AuditEvent, User.email).join(User, User.id == AuditEvent.actor_user_id, isouter=True)
                 .where(AuditEvent.organization_id == p.organization_id,
                        or_(AuditEvent.entity_id == pid, AuditEvent.entity_id.in_(related)))
                 .order_by(AuditEvent.occurred_at.desc()).limit(100)).all()]

    owner = _owners(db, [pid]).get(pid)
    runs = _specialist_runs(db, pid)  # last: a missing table aborts the transaction

    return ProjectDetail(
        id=pid, name=p.name, description=p.description, status=p.status, organization_id=p.organization_id,
        organization_name=org_name, owner_email=owner, created_at=p.created_at, updated_at=p.updated_at,
        counts=counts, boq=boq, boq_truncated=counts["boq_items"] > _BOQ_LIMIT, documents=docs,
        quotations=list(quotations.values()), compliance_by_result=by_result, compliance_overrides=overrides,
        anomaly_by_status=anomaly_by_status,
        anomaly_flags=[FlagRow(method=f.method, score=float(f.score) if f.score is not None else None,
                               status=f.status, reason=f.reason) for f in flags[:50]],
        reviews=reviews, audit=audit, specialist_runs=runs,
    )


def _specialist_runs(db: Session, project_id: UUID) -> dict[str, Any]:
    from app.models.agent_run import AgentRun

    try:
        rows = db.execute(select(AgentRun.agent, AgentRun.status, AgentRun.confidence, AgentRun.human_review_required,
                                 AgentRun.finished_at)
                          .where(AgentRun.project_id == project_id)
                          .order_by(AgentRun.queued_at.desc()).limit(20)).all()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        db.rollback()
        return {"available": False, "reason": "Specialist run history needs migration 20261207_0013 (not applied)."}
    return {"available": True, "runs": [
        {"agent": a, "status": s, "confidence": float(c) if c is not None else None,
         "human_review_required": h, "finished_at": f.isoformat() if f else None} for a, s, c, h, f in rows]}
