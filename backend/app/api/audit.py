"""Tenant-aware audit event reader (T31 Phase 3.6f-05).

One endpoint — ``GET /audit-events`` — that returns the authenticated
tenant's own audit history. Role allow-list matches ``read_v2`` buyer
reads. Cross-tenant data is literally unreachable: the ``WHERE
organization_id = tenant.organization_id`` clause is the only filter
applied before pagination.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.audit_event import AuditEvent
from app.models.organization_membership import MembershipRole
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope

# Same allow-list used by read_v2 (buyer reads). An approver sees audit
# too so they can review what led to a decision.
_BUYER_READS = [
    MembershipRole.BUYER_OWNER_ADMIN,
    MembershipRole.PROCUREMENT_OFFICER,
    MembershipRole.BUYER_APPROVER,
    # T20–T29: suppliers see their OWN organization's activity log; the
    # organization_id filter below still makes other tenants unreachable.
    MembershipRole.SUPPLIER_OWNER_ADMIN,
    MembershipRole.SUPPLIER_QUOTATION_USER,
]

router = APIRouter()


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    actor_user_id: uuid.UUID | None
    actor_role: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    event_metadata: dict[str, Any]
    request_id: str | None


@router.get("/audit-events", response_model=list[AuditEventRead], tags=["audit"])
def list_audit_events_v2(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    entity_type: str | None = Query(None, max_length=32),
    entity_id: uuid.UUID | None = Query(None),
    action: str | None = Query(None, max_length=64),
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> list[AuditEvent]:
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.organization_id == tenant.organization_id)
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if entity_type is not None:
        stmt = stmt.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == entity_id)
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    return list(db.scalars(stmt).all())
