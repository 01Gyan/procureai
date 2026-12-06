"""Buyer-side T20–T29 endpoints: specialists, agent runs, milestones,
delivery history, evidence location, supplier engagement.

Tenancy: every route uses ``require_v2_tenant_scope`` with buyer roles and
re-checks ownership with an opaque 404, exactly like ``write_v2``. Every
mutation emits an audit event in the same transaction.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.agent_run import AgentRun
from app.models.boq_item import BoqItem
from app.models.delivery_record import DeliveryRecord
from app.models.document import Document
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole
from app.models.project import Project
from app.models.project_milestone import ProjectMilestone, ProjectMilestoneItem
from app.models.supplier import Supplier
from app.models.supplier_engagement import (
    AccessStatus,
    DeliveryCommitment,
    ProjectSupplierAccess,
    SupplierMessage,
)
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.services import agent_runs
from app.services.audit import emit_audit
from app.services.evidence import locate_text
from app.specialists.registry import all_specs, get_spec
from app.specialists.runner import execute

router = APIRouter(tags=["intelligence"])

_READ = [MembershipRole.BUYER_OWNER_ADMIN, MembershipRole.PROCUREMENT_OFFICER, MembershipRole.BUYER_APPROVER]
_WRITE = [MembershipRole.BUYER_OWNER_ADMIN, MembershipRole.PROCUREMENT_OFFICER]
_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _project(db: Session, project_id: uuid.UUID, tenant: TenantContext) -> Project:
    p = db.get(Project, project_id)
    if p is None or p.organization_id != tenant.organization_id:
        raise _NOT_FOUND
    return p


def _owned(db: Session, model: Any, row_id: uuid.UUID, tenant: TenantContext, attr: str = "organization_id") -> Any:
    row = db.get(model, row_id)
    if row is None or getattr(row, attr) != tenant.organization_id:
        raise _NOT_FOUND
    return row


# ---- Specialists ---------------------------------------------------------------

class SpecialistInfo(BaseModel):
    name: str
    task: str
    version: str
    description: str
    method: str
    model_kind: str
    local: bool
    approx_cost_usd: str
    requires_project: bool
    writes: bool
    mcp_tool: str | None
    disclaimer: str


class RunInput(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    as_of: date | None = None


@router.get("/specialists", response_model=list[SpecialistInfo])
def list_specialists(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
) -> list[SpecialistInfo]:
    return [SpecialistInfo(**{k: getattr(s, k) for k in SpecialistInfo.model_fields}) for s in all_specs()]


def _spec_or_404(agent: str):
    try:
        return get_spec(agent)
    except KeyError:
        raise _NOT_FOUND from None


@router.post("/projects/{project_id}/specialists/{agent}/run")
def run_specialist(
    project_id: uuid.UUID, agent: str, body: RunInput, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Synchronous run, traced as an ``agent_run`` (children recorded for handoffs)."""
    spec = _spec_or_404(agent)
    project = _project(db, project_id, tenant)
    env = execute(
        db, agent=spec.name, organization_id=tenant.organization_id, project=project, params=body.params,
        as_of=body.as_of, trace=True, user_id=tenant.user_id, role=tenant.role, correlation_id=_rid(request),
    )
    emit_audit(db, tenant=tenant, action="specialist.run", entity_type="project", entity_id=project.id,
               metadata={"name": spec.name, "status": env["status"]}, request_id=_rid(request))
    db.commit()
    return env


@router.post("/projects/{project_id}/specialists/{agent}/preview")
def preview_specialist(
    project_id: uuid.UUID, agent: str, body: RunInput,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read-only, untraced run — the same mode MCP tools use (``trace=False``,
    ``allow_writes=False``, session rolled back). Writing specialists are
    refused. Works without the ``agent_run`` table; a specialist that reads a
    table from migration 0013 returns an error envelope naming the migration."""
    spec = _spec_or_404(agent)
    if spec.writes:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="specialist_writes_use_run")
    project = _project(db, project_id, tenant)
    try:
        return execute(
            db, agent=spec.name, organization_id=tenant.organization_id, project=project, params=body.params,
            as_of=body.as_of, trace=False, allow_writes=False, user_id=tenant.user_id, role=tenant.role,
        )
    finally:
        db.rollback()


@router.post("/projects/{project_id}/specialists/{agent}/enqueue", status_code=status.HTTP_202_ACCEPTED)
def enqueue_specialist(
    project_id: uuid.UUID, agent: str, body: RunInput, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    spec = _spec_or_404(agent)
    project = _project(db, project_id, tenant)
    params = dict(body.params)
    if body.as_of:
        params["as_of"] = body.as_of.isoformat()
    key = f"{project.id}:{spec.name}:{sorted(params.items())}"[:200]
    try:
        run = agent_runs.enqueue(
            db, organization_id=tenant.organization_id, project_id=project.id, agent=spec.name,
            agent_version=spec.version, params=params, task_key=key, user_id=tenant.user_id,
            role=tenant.role, correlation_id=_rid(request),
        )
    except agent_runs.DuplicateActiveRun as dup:
        raise HTTPException(status_code=409, detail={"code": "already_queued", "run_id": str(dup.existing.id)})
    emit_audit(db, tenant=tenant, action="specialist.enqueued", entity_type="agent_run", entity_id=run.id,
               metadata={"name": spec.name}, request_id=_rid(request))
    db.commit()
    return {"run_id": str(run.id), "status": run.status}


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID | None
    agent: str
    agent_version: str
    status: str
    mode: str
    parent_run_id: uuid.UUID | None
    confidence: Decimal | None
    evidence_count: int
    human_review_required: bool
    human_review_reason: str | None
    error_code: str | None
    attempts: int
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentRunDetail(AgentRunRead):
    input_params: dict[str, Any]
    output: dict[str, Any] | None


@router.get("/agent-runs", response_model=list[AgentRunRead])
def list_agent_runs(
    project_id: uuid.UUID | None = None, agent: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[AgentRun]:
    stmt = select(AgentRun).where(AgentRun.organization_id == tenant.organization_id)
    if project_id:
        stmt = stmt.where(AgentRun.project_id == project_id)
    if agent:
        stmt = stmt.where(AgentRun.agent == agent)
    return list(db.scalars(stmt.order_by(AgentRun.queued_at.desc()).limit(limit)).all())


@router.get("/agent-runs/{run_id}", response_model=AgentRunDetail)
def get_agent_run(
    run_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> AgentRun:
    return _owned(db, AgentRun, run_id, tenant)


# ---- T26 evidence location -----------------------------------------------------

@router.get("/documents/{document_id}/locate")
def locate_in_document(
    document_id: uuid.UUID, text: str = Query(..., min_length=1, max_length=500),
    page_no: int | None = Query(None, ge=1),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = _owned(db, Document, document_id, tenant)
    r = locate_text(doc.extracted, text, page_no=page_no)
    return {"document_id": str(doc.id), "filename": doc.filename, "verification": r.verification,
            "page_no": r.page_no, "excerpt": r.excerpt, "note": r.note}


# ---- Milestones (T23 input) ----------------------------------------------------

class MilestoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    due_date: date
    notes: str | None = Field(None, max_length=2000)
    boq_item_ids: list[uuid.UUID] = Field(default_factory=list)


class MilestoneOut(BaseModel):
    id: uuid.UUID
    name: str
    due_date: date
    notes: str | None
    boq_item_ids: list[uuid.UUID]


def _milestone_out(db: Session, m: ProjectMilestone) -> MilestoneOut:
    ids = list(db.scalars(select(ProjectMilestoneItem.boq_item_id)
                          .where(ProjectMilestoneItem.milestone_id == m.id)).all())
    return MilestoneOut(id=m.id, name=m.name, due_date=m.due_date, notes=m.notes, boq_item_ids=ids)


def _set_milestone_items(db: Session, m: ProjectMilestone, boq_ids: list[uuid.UUID]) -> None:
    valid = set(db.scalars(select(BoqItem.id).where(BoqItem.project_id == m.project_id,
                                                    BoqItem.id.in_(boq_ids))).all()) if boq_ids else set()
    if len(valid) != len(set(boq_ids)):
        raise HTTPException(status_code=422, detail="boq_item_ids must belong to this project")
    db.execute(sa_delete(ProjectMilestoneItem).where(ProjectMilestoneItem.milestone_id == m.id))
    db.add_all([ProjectMilestoneItem(milestone_id=m.id, boq_item_id=b) for b in valid])


@router.get("/projects/{project_id}/milestones", response_model=list[MilestoneOut])
def list_milestones(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[MilestoneOut]:
    _project(db, project_id, tenant)
    ms = db.scalars(select(ProjectMilestone).where(ProjectMilestone.project_id == project_id)
                    .order_by(ProjectMilestone.due_date)).all()
    return [_milestone_out(db, m) for m in ms]


@router.post("/projects/{project_id}/milestones", response_model=MilestoneOut, status_code=201)
def create_milestone(
    project_id: uuid.UUID, body: MilestoneIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> MilestoneOut:
    p = _project(db, project_id, tenant)
    m = ProjectMilestone(project_id=p.id, organization_id=tenant.organization_id, name=body.name,
                         due_date=body.due_date, notes=body.notes, created_by_user_id=tenant.user_id)
    db.add(m)
    db.flush()
    _set_milestone_items(db, m, body.boq_item_ids)
    emit_audit(db, tenant=tenant, action="milestone.created", entity_type="milestone", entity_id=m.id,
               metadata={"name": m.name, "count": len(body.boq_item_ids)}, request_id=_rid(request))
    db.commit()
    return _milestone_out(db, m)


@router.put("/milestones/{milestone_id}", response_model=MilestoneOut)
def update_milestone(
    milestone_id: uuid.UUID, body: MilestoneIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> MilestoneOut:
    m = _owned(db, ProjectMilestone, milestone_id, tenant)
    before = m.due_date.isoformat()
    m.name, m.due_date, m.notes = body.name, body.due_date, body.notes
    _set_milestone_items(db, m, body.boq_item_ids)
    emit_audit(db, tenant=tenant, action="milestone.updated", entity_type="milestone", entity_id=m.id,
               metadata={"before": before, "after": m.due_date.isoformat(), "count": len(body.boq_item_ids)},
               request_id=_rid(request))
    db.commit()
    return _milestone_out(db, m)


@router.delete("/milestones/{milestone_id}", status_code=204)
def delete_milestone(
    milestone_id: uuid.UUID, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> None:
    m = _owned(db, ProjectMilestone, milestone_id, tenant)
    emit_audit(db, tenant=tenant, action="milestone.deleted", entity_type="milestone", entity_id=m.id,
               metadata={"name": m.name}, request_id=_rid(request))
    db.delete(m)
    db.commit()


# ---- Delivery history (T20 input) ----------------------------------------------

class DeliveryIn(BaseModel):
    supplier_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    boq_item_id: uuid.UUID | None = None
    category: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=2000)
    quantity: Decimal | None = Field(None, ge=0)
    ordered_on: date
    promised_on: date | None = None
    delivered_on: date | None = None
    notes: str | None = Field(None, max_length=2000)


class DeliveryOut(DeliveryIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    source: str


@router.get("/delivery-records", response_model=list[DeliveryOut])
def list_deliveries(
    supplier_id: uuid.UUID | None = None, limit: int = Query(200, ge=1, le=1000),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[DeliveryRecord]:
    stmt = select(DeliveryRecord).where(DeliveryRecord.organization_id == tenant.organization_id)
    if supplier_id:
        stmt = stmt.where(DeliveryRecord.supplier_id == supplier_id)
    return list(db.scalars(stmt.order_by(DeliveryRecord.ordered_on.desc()).limit(limit)).all())


@router.post("/delivery-records", response_model=DeliveryOut, status_code=201)
def create_delivery(
    body: DeliveryIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> DeliveryRecord:
    if body.delivered_on and body.delivered_on < body.ordered_on:
        raise HTTPException(status_code=422, detail="delivered_on must not precede ordered_on")
    if body.supplier_id:
        _owned(db, Supplier, body.supplier_id, tenant)
    if body.project_id:
        _project(db, body.project_id, tenant)
    if body.boq_item_id:
        boq = db.get(BoqItem, body.boq_item_id)
        if boq is None or boq.project_id != body.project_id:
            raise HTTPException(status_code=422, detail="boq_item_id must belong to project_id")
    rec = DeliveryRecord(**body.model_dump(), organization_id=tenant.organization_id,
                         source="buyer_entered", created_by_user_id=tenant.user_id)
    if rec.category:
        rec.category = rec.category.strip().lower()
    db.add(rec)
    db.flush()
    emit_audit(db, tenant=tenant, action="delivery_record.created", entity_type="delivery_record",
               entity_id=rec.id, metadata={"status": "delivered" if rec.delivered_on else "outstanding"},
               request_id=_rid(request))
    db.commit()
    return rec


# ---- Supplier engagement (buyer side) ------------------------------------------

class SupplierOrgOut(BaseModel):
    id: uuid.UUID
    name: str


@router.get("/supplier-organizations", response_model=list[SupplierOrgOut])
def list_supplier_orgs(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[SupplierOrgOut]:
    """Directory of active supplier organizations on the platform (id + name only)."""
    rows = db.execute(select(Organization.id, Organization.name).where(
        Organization.kind == OrganizationKind.SUPPLIER.value,
        Organization.status == OrganizationStatus.ACTIVE.value,
    ).order_by(Organization.name)).all()
    return [SupplierOrgOut(id=i, name=n) for i, n in rows]


class InviteIn(BaseModel):
    supplier_organization_id: uuid.UUID
    supplier_id: uuid.UUID | None = None
    message: str | None = Field(None, max_length=4000)
    response_due_at: datetime | None = None
    share_compliance_feedback: bool = False


class AccessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    supplier_organization_id: uuid.UUID
    supplier_id: uuid.UUID | None
    status: str
    message: str | None
    response_due_at: datetime | None
    share_compliance_feedback: bool
    responded_at: datetime | None
    submitted_at: datetime | None
    supplier_name: str | None = None


@router.get("/projects/{project_id}/supplier-access", response_model=list[AccessOut])
def list_access(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[AccessOut]:
    _project(db, project_id, tenant)
    rows = db.execute(
        select(ProjectSupplierAccess, Organization.name)
        .join(Organization, Organization.id == ProjectSupplierAccess.supplier_organization_id)
        .where(ProjectSupplierAccess.project_id == project_id,
               ProjectSupplierAccess.buyer_organization_id == tenant.organization_id)
    ).all()
    return [AccessOut.model_validate(a).model_copy(update={"supplier_name": n}) for a, n in rows]


@router.post("/projects/{project_id}/supplier-access", response_model=AccessOut, status_code=201)
def invite_supplier(
    project_id: uuid.UUID, body: InviteIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> AccessOut:
    p = _project(db, project_id, tenant)
    org = db.get(Organization, body.supplier_organization_id)
    if org is None or org.kind != OrganizationKind.SUPPLIER.value or org.status != OrganizationStatus.ACTIVE.value:
        raise _NOT_FOUND
    if body.supplier_id:
        _owned(db, Supplier, body.supplier_id, tenant)
    exists = db.scalar(select(ProjectSupplierAccess.id).where(
        ProjectSupplierAccess.project_id == p.id,
        ProjectSupplierAccess.supplier_organization_id == org.id))
    if exists:
        raise HTTPException(status_code=409, detail="already_invited")
    a = ProjectSupplierAccess(
        project_id=p.id, buyer_organization_id=tenant.organization_id, supplier_organization_id=org.id,
        supplier_id=body.supplier_id, message=body.message, response_due_at=body.response_due_at,
        share_compliance_feedback=body.share_compliance_feedback, invited_by_user_id=tenant.user_id,
        status=AccessStatus.INVITED.value,
    )
    db.add(a)
    db.flush()
    emit_audit(db, tenant=tenant, action="supplier_access.invited", entity_type="supplier_access",
               entity_id=a.id, metadata={"name": org.name, "status": a.status}, request_id=_rid(request))
    db.commit()
    return AccessOut.model_validate(a).model_copy(update={"supplier_name": org.name})


class AccessPatch(BaseModel):
    share_compliance_feedback: bool | None = None
    supplier_id: uuid.UUID | None = None


@router.patch("/supplier-access/{access_id}", response_model=AccessOut)
def patch_access(
    access_id: uuid.UUID, body: AccessPatch, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> AccessOut:
    a = _owned(db, ProjectSupplierAccess, access_id, tenant, attr="buyer_organization_id")
    if body.supplier_id is not None:
        _owned(db, Supplier, body.supplier_id, tenant)
        a.supplier_id = body.supplier_id
    if body.share_compliance_feedback is not None:
        before = a.share_compliance_feedback
        a.share_compliance_feedback = body.share_compliance_feedback
        emit_audit(db, tenant=tenant, action="supplier_access.feedback_sharing_changed",
                   entity_type="supplier_access", entity_id=a.id,
                   metadata={"before": before, "after": a.share_compliance_feedback}, request_id=_rid(request))
    db.commit()
    return AccessOut.model_validate(a)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    access_id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    direction: str
    subject: str
    body: str
    boq_item_id: uuid.UUID | None
    response: str | None
    responded_at: datetime | None
    created_at: datetime


class MessageIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    boq_item_id: uuid.UUID | None = None


class RespondIn(BaseModel):
    response: str = Field(min_length=1, max_length=8000)


@router.get("/projects/{project_id}/supplier-messages", response_model=list[MessageOut])
def list_project_messages(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[SupplierMessage]:
    _project(db, project_id, tenant)
    return list(db.scalars(select(SupplierMessage).where(
        SupplierMessage.project_id == project_id,
        SupplierMessage.buyer_organization_id == tenant.organization_id,
    ).order_by(SupplierMessage.created_at.desc())).all())


@router.post("/supplier-access/{access_id}/delivery-actions", response_model=MessageOut, status_code=201)
def send_delivery_action(
    access_id: uuid.UUID, body: MessageIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> SupplierMessage:
    """Buyer → supplier delivery-action request (e.g. a T23 mitigation). Never changes orders."""
    a = _owned(db, ProjectSupplierAccess, access_id, tenant, attr="buyer_organization_id")
    if body.boq_item_id:
        boq = db.get(BoqItem, body.boq_item_id)
        if boq is None or boq.project_id != a.project_id:
            raise HTTPException(status_code=422, detail="boq_item_id must belong to this project")
    msg = SupplierMessage(
        access_id=a.id, project_id=a.project_id, buyer_organization_id=a.buyer_organization_id,
        supplier_organization_id=a.supplier_organization_id, kind="delivery_action",
        direction="buyer_to_supplier", subject=body.subject, body=body.body, boq_item_id=body.boq_item_id,
        created_by_user_id=tenant.user_id,
    )
    db.add(msg)
    db.flush()
    emit_audit(db, tenant=tenant, action="supplier_message.sent", entity_type="supplier_message",
               entity_id=msg.id, metadata={"kind": msg.kind}, request_id=_rid(request))
    db.commit()
    return msg


@router.post("/supplier-messages/{message_id}/respond", response_model=MessageOut)
def answer_clarification(
    message_id: uuid.UUID, body: RespondIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_WRITE)),
    db: Session = Depends(get_db),
) -> SupplierMessage:
    msg = _owned(db, SupplierMessage, message_id, tenant, attr="buyer_organization_id")
    if msg.direction != "supplier_to_buyer":
        raise HTTPException(status_code=422, detail="only supplier clarifications can be answered here")
    msg.response, msg.responded_by_user_id = body.response, tenant.user_id
    msg.responded_at = datetime.now(timezone.utc)
    emit_audit(db, tenant=tenant, action="supplier_message.answered", entity_type="supplier_message",
               entity_id=msg.id, metadata={"kind": msg.kind}, request_id=_rid(request))
    db.commit()
    return msg


class CommitmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    access_id: uuid.UUID
    boq_item_id: uuid.UUID
    committed_delivery_date: date
    lead_time_weeks: int | None
    notes: str | None
    updated_at: datetime | None = None


@router.get("/projects/{project_id}/delivery-commitments", response_model=list[CommitmentOut])
def list_commitments(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_READ)),
    db: Session = Depends(get_db),
) -> list[DeliveryCommitment]:
    _project(db, project_id, tenant)
    return list(db.scalars(select(DeliveryCommitment).where(
        DeliveryCommitment.project_id == project_id,
        DeliveryCommitment.buyer_organization_id == tenant.organization_id)).all())
