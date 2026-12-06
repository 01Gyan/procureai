"""Supplier-side portal (T20–T29 supplier dashboard backend).

A supplier organization sees ONLY projects it was invited to (a
``project_supplier_access`` row naming it) and, within those, only:
the buyer's BOQ requirements, its own submissions / messages /
commitments, and compliance feedback on its own quote lines when the
buyer opted in. Competing bids, prices, reviewer notes and buyer
evaluations are never selected. Everything is keyed by the
authenticated supplier organization id — never by client input.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier_credential import CredentialCategory, SupplierCredential
from app.models.supplier_engagement import (
    AccessStatus,
    DeliveryCommitment,
    ProjectSupplierAccess,
    SupplierMessage,
)
from app.schemas.account import OrganizationRenameIn
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.services.audit import emit_audit
from app.storage import DocumentStorageError, DocumentStore, get_document_store

router = APIRouter(prefix="/supplier", tags=["supplier-portal"])

_ANY = [MembershipRole.SUPPLIER_OWNER_ADMIN, MembershipRole.SUPPLIER_QUOTATION_USER]
_OWNER = [MembershipRole.SUPPLIER_OWNER_ADMIN]
_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
_ENGAGED = {AccessStatus.ACCEPTED.value, AccessStatus.SUBMITTED.value}

# Supplier quotation uploads are tighter than the general document store
# allowlist: suppliers can only submit a PDF or Excel. CSV/DOCX/DOC are
# refused so the supplier portal cannot be used to inject formats the
# buyer's quotation parser does not handle as a priced-row source. Kept
# in sync with QUOTATION_ALLOWED_EXTENSIONS in SupplierOpportunity.tsx.
_QUOTATION_ALLOWED_EXTS: frozenset[str] = frozenset({".pdf", ".xlsx", ".xls"})


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _access(db: Session, access_id: uuid.UUID, tenant: TenantContext, *, engaged: bool = False) -> ProjectSupplierAccess:
    a = db.get(ProjectSupplierAccess, access_id)
    if a is None or a.supplier_organization_id != tenant.organization_id:
        raise _NOT_FOUND
    if engaged and a.status not in _ENGAGED:
        raise HTTPException(status_code=409, detail="accept_invitation_first")
    return a


def _audit_both(db: Session, tenant: TenantContext, a: ProjectSupplierAccess, **kw: Any) -> None:
    """Record supplier actions in the supplier's log AND the buyer's (same actor)."""
    emit_audit(db, tenant=tenant, **kw)
    buyer = TenantContext(organization_id=a.buyer_organization_id, organization_kind=OrganizationKind.BUYER.value,
                          user_id=tenant.user_id, role=tenant.role)
    emit_audit(db, tenant=buyer, **kw)


# ---- Profile (organisation tables only — works without migration 0013) ----------

class ProfileOut(BaseModel):
    organization_id: uuid.UUID
    name: str
    status: str
    created_at: datetime
    your_role: str
    member_count: int


@router.get("/profile", response_model=ProfileOut)
def supplier_profile(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> ProfileOut:
    org = db.get(Organization, tenant.organization_id)
    if org is None or org.kind != OrganizationKind.SUPPLIER.value:
        raise _NOT_FOUND
    members = db.scalar(select(func.count()).select_from(OrganizationMembership)
                        .where(OrganizationMembership.organization_id == org.id)) or 0
    return ProfileOut(organization_id=org.id, name=org.name, status=org.status, created_at=org.created_at,
                      your_role=tenant.role, member_count=members)


@router.patch("/profile", response_model=ProfileOut)
def rename_supplier_organization(
    payload: OrganizationRenameIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_OWNER)),
    db: Session = Depends(get_db),
) -> ProfileOut:
    """Rename the caller's OWN supplier organisation. Owner-admin only; the
    org id comes from the signed session, so no cross-tenant rename is
    possible. Name only — kind/status/created_at preserved. Mirrors the admin
    ``organization.renamed`` audit event (before/after). Works without
    migration 0013 (organisation tables only)."""
    org = db.get(Organization, tenant.organization_id)
    if org is None or org.kind != OrganizationKind.SUPPLIER.value:
        raise _NOT_FOUND
    name = payload.name.strip()
    if not name or len(name) > 200:
        raise HTTPException(status_code=422, detail="invalid_name")
    before, org.name = org.name, name
    emit_audit(db, tenant=tenant, action="organization.renamed", entity_type="organization",
               entity_id=org.id, metadata={"before": before, "after": name}, request_id=_rid(request))
    db.commit()
    db.refresh(org)
    members = db.scalar(select(func.count()).select_from(OrganizationMembership)
                        .where(OrganizationMembership.organization_id == org.id)) or 0
    return ProfileOut(organization_id=org.id, name=org.name, status=org.status, created_at=org.created_at,
                      your_role=tenant.role, member_count=members)


# ---- Opportunities ---------------------------------------------------------------

class OpportunityOut(BaseModel):
    access_id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    buyer_name: str
    status: str
    message: str | None
    response_due_at: datetime | None
    share_compliance_feedback: bool
    invited_at: datetime | None
    submitted_at: datetime | None


@router.get("/opportunities", response_model=list[OpportunityOut])
def list_opportunities(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[OpportunityOut]:
    rows = db.execute(
        select(ProjectSupplierAccess, Project.name, Organization.name)
        .join(Project, Project.id == ProjectSupplierAccess.project_id)
        .join(Organization, Organization.id == ProjectSupplierAccess.buyer_organization_id)
        .where(ProjectSupplierAccess.supplier_organization_id == tenant.organization_id)
        .order_by(ProjectSupplierAccess.created_at.desc())
    ).all()
    return [OpportunityOut(
        access_id=a.id, project_id=a.project_id, project_name=pn, buyer_name=bn, status=a.status,
        message=a.message, response_due_at=a.response_due_at, share_compliance_feedback=a.share_compliance_feedback,
        invited_at=a.created_at, submitted_at=a.submitted_at,
    ) for a, pn, bn in rows]


class RespondInvite(BaseModel):
    accept: bool


@router.post("/opportunities/{access_id}/respond", response_model=OpportunityOut)
def respond_invitation(
    access_id: uuid.UUID, body: RespondInvite, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_OWNER)),
    db: Session = Depends(get_db),
) -> OpportunityOut:
    a = _access(db, access_id, tenant)
    if a.status != AccessStatus.INVITED.value:
        raise HTTPException(status_code=409, detail="already_responded")
    a.status = (AccessStatus.ACCEPTED if body.accept else AccessStatus.DECLINED).value
    a.responded_at = datetime.now(timezone.utc)
    _audit_both(db, tenant, a, action="supplier_access.responded", entity_type="supplier_access",
                entity_id=a.id, metadata={"status": a.status}, request_id=_rid(request))
    db.commit()
    return next(o for o in list_opportunities(tenant, db) if o.access_id == a.id)


class BoqLineOut(BaseModel):
    id: uuid.UUID
    line_no: int
    item_code: str | None
    description: str | None
    specification: str | None
    quantity: Decimal | None
    unit: str | None
    requirements: dict[str, Any]
    mandatory: list[str]


@router.get("/opportunities/{access_id}/boq", response_model=list[BoqLineOut])
def opportunity_boq(
    access_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[BoqLineOut]:
    a = _access(db, access_id, tenant, engaged=True)
    out = []
    for b in db.scalars(select(BoqItem).where(BoqItem.project_id == a.project_id).order_by(BoqItem.line_no)).all():
        env = b.attributes or {}
        attrs = env.get("attributes") if isinstance(env.get("attributes"), dict) else {}
        out.append(BoqLineOut(id=b.id, line_no=b.line_no, item_code=b.item_code, description=b.description,
                              specification=b.specification, quantity=b.quantity, unit=b.unit,
                              requirements=attrs, mandatory=list(env.get("mandatory") or [])))
    return out


# ---- Submissions -------------------------------------------------------------------

class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    parse_status: str
    created_at: datetime


@router.get("/opportunities/{access_id}/submissions", response_model=list[SubmissionOut])
def list_submissions(
    access_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[Document]:
    a = _access(db, access_id, tenant)
    return list(db.scalars(select(Document).where(
        Document.project_id == a.project_id,
        Document.uploader_organization_id == tenant.organization_id,
    ).order_by(Document.created_at.desc())).all())


@router.post("/opportunities/{access_id}/submissions", response_model=SubmissionOut, status_code=201)
def submit_quotation(
    access_id: uuid.UUID, request: Request, file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> Document:
    """Upload a quotation into the buyer's project. The buyer still extracts / parses / reviews it."""
    a = _access(db, access_id, tenant, engaged=True)
    # Enforce the supplier-quotation allowlist BEFORE storing anything on
    # disk — the general store accepts more formats than suppliers may
    # submit (docx / doc / csv). The browser's ``accept`` attribute is
    # advisory and cannot be relied on.
    raw_name = (file.filename or "").strip().lower()
    ext = raw_name[raw_name.rfind("."):] if "." in raw_name else ""
    if ext not in _QUOTATION_ALLOWED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                "unsupported_quotation_format: only PDF, XLSX and XLS files "
                "may be uploaded as quotations"
            ),
        )
    try:
        stored = store.save(file)
    except DocumentStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    doc = Document(
        project_id=a.project_id, type=DocumentType.QUOTATION.value, filename=stored.original_filename,
        storage_ref=stored.storage_ref, parse_status=DocumentParseStatus.PENDING.value,
        organization_id=a.buyer_organization_id, uploader_organization_id=tenant.organization_id,
    )
    db.add(doc)
    db.flush()
    a.status, a.submitted_at = AccessStatus.SUBMITTED.value, datetime.now(timezone.utc)
    _audit_both(db, tenant, a, action="supplier_submission.uploaded", entity_type="document", entity_id=doc.id,
                metadata={"filename": doc.filename, "kind": doc.type}, request_id=_rid(request))
    db.commit()
    db.refresh(doc)
    return doc


# ---- Clarifications & delivery actions ---------------------------------------------

class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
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


@router.get("/opportunities/{access_id}/messages", response_model=list[MessageOut])
def list_messages(
    access_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[SupplierMessage]:
    a = _access(db, access_id, tenant)
    return list(db.scalars(select(SupplierMessage).where(
        SupplierMessage.access_id == a.id,
        SupplierMessage.supplier_organization_id == tenant.organization_id,
    ).order_by(SupplierMessage.created_at.desc())).all())


@router.post("/opportunities/{access_id}/clarifications", response_model=MessageOut, status_code=201)
def ask_clarification(
    access_id: uuid.UUID, body: MessageIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> SupplierMessage:
    a = _access(db, access_id, tenant, engaged=True)
    if body.boq_item_id:
        b = db.get(BoqItem, body.boq_item_id)
        if b is None or b.project_id != a.project_id:
            raise HTTPException(status_code=422, detail="boq_item_id must belong to this project")
    msg = SupplierMessage(
        access_id=a.id, project_id=a.project_id, buyer_organization_id=a.buyer_organization_id,
        supplier_organization_id=tenant.organization_id, kind="clarification", direction="supplier_to_buyer",
        subject=body.subject, body=body.body, boq_item_id=body.boq_item_id, created_by_user_id=tenant.user_id,
    )
    db.add(msg)
    db.flush()
    _audit_both(db, tenant, a, action="supplier_message.sent", entity_type="supplier_message",
                entity_id=msg.id, metadata={"kind": msg.kind}, request_id=_rid(request))
    db.commit()
    return msg


@router.post("/messages/{message_id}/respond", response_model=MessageOut)
def respond_delivery_action(
    message_id: uuid.UUID, body: RespondIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> SupplierMessage:
    msg = db.get(SupplierMessage, message_id)
    if msg is None or msg.supplier_organization_id != tenant.organization_id:
        raise _NOT_FOUND
    if msg.direction != "buyer_to_supplier":
        raise HTTPException(status_code=422, detail="only buyer requests can be answered here")
    msg.response, msg.responded_by_user_id = body.response, tenant.user_id
    msg.responded_at = datetime.now(timezone.utc)
    a = db.get(ProjectSupplierAccess, msg.access_id)
    _audit_both(db, tenant, a, action="supplier_message.answered", entity_type="supplier_message",
                entity_id=msg.id, metadata={"kind": msg.kind}, request_id=_rid(request))
    db.commit()
    return msg


# ---- Delivery commitments (T23 input) ------------------------------------------------

class CommitmentIn(BaseModel):
    boq_item_id: uuid.UUID
    committed_delivery_date: date
    lead_time_weeks: int | None = Field(None, ge=0, le=520)
    notes: str | None = Field(None, max_length=2000)


class CommitmentOut(CommitmentIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


@router.get("/opportunities/{access_id}/commitments", response_model=list[CommitmentOut])
def list_commitments(
    access_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[DeliveryCommitment]:
    a = _access(db, access_id, tenant)
    return list(db.scalars(select(DeliveryCommitment).where(DeliveryCommitment.access_id == a.id)).all())


@router.put("/opportunities/{access_id}/commitments", response_model=CommitmentOut)
def upsert_commitment(
    access_id: uuid.UUID, body: CommitmentIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> DeliveryCommitment:
    a = _access(db, access_id, tenant, engaged=True)
    b = db.get(BoqItem, body.boq_item_id)
    if b is None or b.project_id != a.project_id:
        raise HTTPException(status_code=422, detail="boq_item_id must belong to this project")
    c = db.scalar(select(DeliveryCommitment).where(DeliveryCommitment.access_id == a.id,
                                                   DeliveryCommitment.boq_item_id == b.id))
    before = c.committed_delivery_date.isoformat() if c else None
    if c is None:
        c = DeliveryCommitment(access_id=a.id, project_id=a.project_id, boq_item_id=b.id,
                               buyer_organization_id=a.buyer_organization_id,
                               supplier_organization_id=tenant.organization_id, created_by_user_id=tenant.user_id,
                               committed_delivery_date=body.committed_delivery_date)
        db.add(c)
    c.committed_delivery_date, c.lead_time_weeks, c.notes = body.committed_delivery_date, body.lead_time_weeks, body.notes
    db.flush()
    _audit_both(db, tenant, a, action="delivery_commitment.saved", entity_type="delivery_commitment",
                entity_id=c.id, metadata={"before": before, "after": c.committed_delivery_date.isoformat()},
                request_id=_rid(request))
    db.commit()
    return c


# ---- Compliance feedback (opt-in by the buyer) ---------------------------------------

class FeedbackOut(BaseModel):
    boq_line_no: int | None
    quote_line_no: int
    attribute: str
    required_value: str
    quoted_value: str | None
    result: str
    reason: str
    mandatory: bool


@router.get("/opportunities/{access_id}/compliance-feedback", response_model=list[FeedbackOut])
def compliance_feedback(
    access_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[FeedbackOut]:
    a = _access(db, access_id, tenant)
    if not a.share_compliance_feedback:
        raise HTTPException(status_code=403, detail="feedback_not_shared")
    rows = db.execute(
        select(ComplianceCheck, QuoteItem.line_no, BoqItem.line_no)
        .join(QuoteItem, QuoteItem.id == ComplianceCheck.quote_item_id)
        .join(Document, Document.id == QuoteItem.source_document_id)
        .outerjoin(BoqItem, BoqItem.id == ComplianceCheck.boq_item_id)
        .where(ComplianceCheck.project_id == a.project_id,
               Document.uploader_organization_id == tenant.organization_id)  # own quote lines only
        .order_by(QuoteItem.line_no)
    ).all()
    # Reviewer notes / override reasons are internal buyer evaluation — not exposed.
    return [FeedbackOut(boq_line_no=bl, quote_line_no=ql, attribute=c.attribute, required_value=c.required_value,
                        quoted_value=c.quoted_value, result=c.effective_result, reason=c.reason,
                        mandatory=bool(c.mandatory)) for c, ql, bl in rows]


# ---- Credentials (T22 input) -------------------------------------------------------------

class CredentialIn(BaseModel):
    category: CredentialCategory
    title: str = Field(min_length=1, max_length=200)
    issuer: str | None = Field(None, max_length=200)
    reference_no: str | None = Field(None, max_length=100)
    valid_from: date | None = None
    valid_until: date | None = None
    source_url: HttpUrl | None = None
    notes: str | None = Field(None, max_length=2000)


class CredentialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    category: str
    title: str
    issuer: str | None
    reference_no: str | None
    valid_from: date | None
    valid_until: date | None
    source_url: str | None
    notes: str | None


@router.get("/credentials", response_model=list[CredentialOut])
def list_credentials(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_ANY)),
    db: Session = Depends(get_db),
) -> list[SupplierCredential]:
    return list(db.scalars(select(SupplierCredential).where(
        SupplierCredential.supplier_organization_id == tenant.organization_id
    ).order_by(SupplierCredential.category, SupplierCredential.title)).all())


@router.post("/credentials", response_model=CredentialOut, status_code=201)
def add_credential(
    body: CredentialIn, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_OWNER)),
    db: Session = Depends(get_db),
) -> SupplierCredential:
    if body.valid_from and body.valid_until and body.valid_until < body.valid_from:
        raise HTTPException(status_code=422, detail="valid_until must not precede valid_from")
    c = SupplierCredential(**{**body.model_dump(), "category": body.category.value,
                              "source_url": str(body.source_url) if body.source_url else None},
                           supplier_organization_id=tenant.organization_id, created_by_user_id=tenant.user_id)
    db.add(c)
    db.flush()
    # "credential" is a blocked audit substring, hence the entity name.
    emit_audit(db, tenant=tenant, action="supplier_record.added", entity_type="supplier_record",
               entity_id=c.id, metadata={"kind": c.category}, request_id=_rid(request))
    db.commit()
    return c


@router.delete("/credentials/{credential_id}", status_code=204)
def delete_credential(
    credential_id: uuid.UUID, request: Request,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_OWNER)),
    db: Session = Depends(get_db),
) -> None:
    c = db.get(SupplierCredential, credential_id)
    if c is None or c.supplier_organization_id != tenant.organization_id:
        raise _NOT_FOUND
    emit_audit(db, tenant=tenant, action="supplier_record.removed", entity_type="supplier_record",
               entity_id=c.id, metadata={"kind": c.category}, request_id=_rid(request))
    db.delete(c)
    db.commit()
