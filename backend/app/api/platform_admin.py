"""Platform workspace read models + invitation management (Super Admin / Admin).

Mounted in ``main.py`` behind ``require_platform_admin`` (Super Admin OR
Admin). Endpoints that only the Super Admin may use ALSO declare
``require_platform_super_admin`` themselves:

| Endpoint                                   | Super Admin | Admin |
|--------------------------------------------|:-----------:|:-----:|
| GET  /admin/overview                       | yes         | yes (no activity feed) |
| GET  /admin/invitations                    | yes         | yes   |
| POST /admin/invitations/{id}/revoke        | yes         | yes   |
| GET  /admin/organizations/{id}/members     | yes         | no    |
| GET  /admin/audit-events                   | yes         | no    |
| GET  /admin/settings                       | yes         | no    |

Every figure comes from existing tables (organization, app_user,
organization_membership, organization_registration, organization_invitation,
audit_event). Nothing here needs migration 0013. Revoking an invitation uses
existing columns: it sets ``expires_at`` to now (so the token can never be
accepted) and records an ``invitation.revoked`` audit event, which is how the
"revoked" status is derived.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import SessionUser
from app.config import Settings, get_settings
from app.db.session import get_db
from app.mcp.tenant import verifier_from_settings
from app.models.audit_event import AuditEvent
from app.models.organization import Organization, OrganizationKind
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.organization_registration import OrganizationRegistration
from app.models.user import User, UserStatus
from app.security.admin_auth import require_platform_admin, require_platform_super_admin
from app.security.tenant_auth import TenantContext
from app.services.audit import emit_audit

router = APIRouter(prefix="/admin", tags=["admin-platform"])

InvitationStatus = Literal["pending", "accepted", "expired", "revoked"]
_SUPER = "platform_super_admin"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- overview
class ActivityItem(BaseModel):
    occurred_at: datetime
    action: str
    entity_type: str
    organization_name: str | None
    actor_role: str | None


class OverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    users_by_status: dict[str, int]
    registrations_by_status: dict[str, int]
    invitations_by_status: dict[str, int]
    # None for Admin: the platform-wide activity feed is Super Admin only.
    recent_activity: list[ActivityItem] | None


def _revoked_ids(db: Session, ids: list[UUID] | None = None) -> set[UUID]:
    stmt = select(AuditEvent.entity_id).where(AuditEvent.action == "invitation.revoked")
    if ids is not None:
        if not ids:
            return set()
        stmt = stmt.where(AuditEvent.entity_id.in_(ids))
    return {r for r in db.scalars(stmt) if r is not None}


def _invitation_status(inv: OrganizationInvitation, revoked: set[UUID], now: datetime) -> InvitationStatus:
    if inv.used_at is not None:
        return "accepted"
    if inv.id in revoked:
        return "revoked"
    if _aware(inv.expires_at) <= now:
        return "expired"
    return "pending"


@router.get("/overview", response_model=OverviewResponse)
def overview(
    actor: SessionUser = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> OverviewResponse:
    users = {s.value: 0 for s in UserStatus}
    for st, n in db.execute(select(User.status, func.count()).group_by(User.status)):
        users[str(st)] = int(n)
    regs = {"pending": 0, "approved": 0, "rejected": 0}
    for st, n in db.execute(
        select(OrganizationRegistration.status, func.count()).group_by(OrganizationRegistration.status)
    ):
        regs[str(st)] = int(n)
    now = _now()
    revoked = _revoked_ids(db)
    invs = {"pending": 0, "accepted": 0, "expired": 0, "revoked": 0}
    for inv in db.scalars(select(OrganizationInvitation)):
        invs[_invitation_status(inv, revoked, now)] += 1
    activity = None
    if actor.role == _SUPER:
        rows = db.execute(
            select(AuditEvent, Organization.name)
            .join(Organization, Organization.id == AuditEvent.organization_id, isouter=True)
            .order_by(AuditEvent.occurred_at.desc())
            .limit(10)
        ).all()
        activity = [ActivityItem(occurred_at=e.occurred_at, action=e.action, entity_type=e.entity_type,
                                 organization_name=name, actor_role=e.actor_role) for e, name in rows]
    return OverviewResponse(users_by_status=users, registrations_by_status=regs,
                            invitations_by_status=invs, recent_activity=activity)


# ---------------------------------------------------------------- invitations
class InvitationRow(BaseModel):
    id: UUID
    organization_id: UUID
    organization_name: str | None
    organization_kind: str | None
    email: str
    role: str
    status: InvitationStatus
    expires_at: datetime
    used_at: datetime | None
    created_at: datetime


class InvitationListResponse(BaseModel):
    items: list[InvitationRow]
    total: int
    page: int
    page_size: int
    total_pages: int


@router.get("/invitations", response_model=InvitationListResponse)
def list_invitations(
    status_: InvitationStatus | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> InvitationListResponse:
    stmt = (select(OrganizationInvitation, Organization)
            .join(Organization, Organization.id == OrganizationInvitation.organization_id, isouter=True)
            .order_by(OrganizationInvitation.created_at.desc()))
    if q and q.strip():
        term = f"%{q.strip().lower()}%"
        stmt = stmt.where(func.lower(OrganizationInvitation.email).like(term)
                          | func.lower(Organization.name).like(term))
    rows = db.execute(stmt).all()
    now = _now()
    revoked = _revoked_ids(db, [inv.id for inv, _ in rows])
    items = [
        InvitationRow(id=inv.id, organization_id=inv.organization_id,
                      organization_name=org.name if org else None, organization_kind=org.kind if org else None,
                      email=inv.email, role=inv.role, status=_invitation_status(inv, revoked, now),
                      expires_at=inv.expires_at, used_at=inv.used_at, created_at=inv.created_at)
        for inv, org in rows
    ]
    # Status is derived, so it is filtered after derivation (invitation counts are small).
    if status_ is not None:
        items = [i for i in items if i.status == status_]
    total = len(items)
    start = (page - 1) * page_size
    return InvitationListResponse(items=items[start:start + page_size], total=total, page=page,
                                  page_size=page_size, total_pages=ceil(total / page_size) if total else 0)


@router.post("/invitations/{invitation_id}/revoke", response_model=InvitationRow)
def revoke_invitation(
    invitation_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> InvitationRow:
    inv = db.get(OrganizationInvitation, invitation_id)
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="invitation_not_found")
    now = _now()
    current = _invitation_status(inv, _revoked_ids(db, [inv.id]), now)
    if current != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"invitation_{current}")
    org = db.get(Organization, inv.organization_id)
    inv.expires_at = now  # the accept endpoint refuses expired tokens
    assert actor.user_id is not None
    emit_audit(
        db,
        tenant=TenantContext(user_id=actor.user_id, organization_id=inv.organization_id,
                             organization_kind=org.kind if org else OrganizationKind.BUYER.value,
                             role=actor.role or _SUPER),
        action="invitation.revoked", entity_type="invitation", entity_id=inv.id,
        metadata={"role": inv.role}, request_id=getattr(request.state, "request_id", None),
    )
    db.commit()
    return InvitationRow(id=inv.id, organization_id=inv.organization_id,
                         organization_name=org.name if org else None, organization_kind=org.kind if org else None,
                         email=inv.email, role=inv.role, status="revoked", expires_at=inv.expires_at,
                         used_at=inv.used_at, created_at=inv.created_at)


# ---------------------------------------------------------------- org members (Super Admin)
class MemberRow(BaseModel):
    user_id: UUID
    email: str
    user_status: str
    role: str


@router.get("/organizations/{organization_id}/members", response_model=list[MemberRow])
def organization_members(
    organization_id: UUID,
    _actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> list[MemberRow]:
    if db.get(Organization, organization_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="organization_not_found")
    rows = db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == organization_id)
        .order_by(User.email)
    ).all()
    return [MemberRow(user_id=u.id, email=u.email, user_status=u.status, role=m.role) for m, u in rows]


# ---------------------------------------------------------------- platform audit (Super Admin)
class AuditRow(BaseModel):
    id: UUID
    occurred_at: datetime
    action: str
    entity_type: str
    entity_id: UUID | None
    organization_id: UUID
    organization_name: str | None
    actor_email: str | None
    actor_role: str | None
    metadata: dict


class AuditListResponse(BaseModel):
    items: list[AuditRow]
    total: int
    page: int
    page_size: int
    total_pages: int


@router.get("/audit-events", response_model=AuditListResponse)
def platform_audit(
    action: str | None = Query(None, max_length=64),
    entity_type: str | None = Query(None, max_length=32),
    organization_id: UUID | None = Query(None),
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    _actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> AuditListResponse:
    conds = []
    if action and action.strip():
        conds.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if entity_type and entity_type.strip():
        conds.append(AuditEvent.entity_type == entity_type.strip())
    if organization_id is not None:
        conds.append(AuditEvent.organization_id == organization_id)
    if since is not None:
        conds.append(AuditEvent.occurred_at >= since)
    if until is not None:
        conds.append(AuditEvent.occurred_at <= until)
    total = int(db.scalar(select(func.count()).select_from(AuditEvent).where(*conds)) or 0)
    rows = db.execute(
        select(AuditEvent, Organization.name, User.email)
        .join(Organization, Organization.id == AuditEvent.organization_id, isouter=True)
        .join(User, User.id == AuditEvent.actor_user_id, isouter=True)
        .where(*conds)
        .order_by(AuditEvent.occurred_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = [AuditRow(id=e.id, occurred_at=e.occurred_at, action=e.action, entity_type=e.entity_type,
                      entity_id=e.entity_id, organization_id=e.organization_id, organization_name=oname,
                      actor_email=email, actor_role=e.actor_role, metadata=e.event_metadata or {})
             for e, oname, email in rows]
    return AuditListResponse(items=items, total=total, page=page, page_size=page_size,
                             total_pages=ceil(total / page_size) if total else 0)


# ---------------------------------------------------------------- settings (Super Admin, read-only)
class PlatformSettings(BaseModel):
    """Non-secret, read-only view. Changing any of these is an .env /
    deployment change made by the operator, never through the API."""
    app_env: str
    session_ttl_seconds: int
    mcp_http_enabled: bool
    mcp_tokens_configured: bool
    mcp_token_ttl_seconds: int
    mcp_required_scopes: list[str]
    allowed_origins: list[str]


@router.get("/settings", response_model=PlatformSettings)
def platform_settings(
    _actor: SessionUser = Depends(require_platform_super_admin),
    settings: Settings = Depends(get_settings),
) -> PlatformSettings:
    return PlatformSettings(
        app_env=settings.app_env,
        session_ttl_seconds=settings.procureai_session_ttl_seconds,
        mcp_http_enabled=bool(settings.mcp_http_enabled),
        mcp_tokens_configured=verifier_from_settings(settings) is not None,
        mcp_token_ttl_seconds=settings.mcp_http_token_ttl_seconds,
        mcp_required_scopes=[s.strip() for s in settings.mcp_http_required_scopes.split(",") if s.strip()],
        allowed_origins=[o.strip() for o in settings.allowed_origins.split(",") if o.strip()],
    )
