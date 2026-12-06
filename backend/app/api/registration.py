"""Public self-registration + invitation accept + Platform Admin approval
(T31 Phase 3.6h).

Routers exposed:

* ``public_router`` — unauthenticated, CSRF-exempt:
    - ``POST /register``                        submit a buyer/supplier request
    - ``GET  /register/invitations/{token}``    preview an invitation
    - ``POST /register/invitations/{token}/accept``   accept an invitation
* ``admin_router`` — guarded by ``require_platform_admin`` (Super Admin or Admin, in main):
    - ``GET  /admin/registrations``             list requests (filterable)
    - ``GET  /admin/registrations/{id}``        detail
    - ``POST /admin/registrations/{id}/approve``
    - ``POST /admin/registrations/{id}/reject``
    - ``POST /admin/invitations``               create an invitation

Audit events emitted (same session, before commit):
``registration.submitted``, ``registration.approved``, ``registration.rejected``,
``invitation.created``, ``invitation.accepted``. The approval also emits
``organization.activated`` because the new org is activated by this handler.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from math import ceil
from typing import Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import SessionUser
from app.db.session import get_db
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.organization_registration import (
    OrganizationRegistration,
    RegistrationStatus,
)
from app.models.user import User, UserStatus
from app.security.admin_auth import require_platform_admin
from app.security.passwords import hash_password
from app.security.rate_limit import FixedWindowRateLimiter
from app.security.tenant_auth import TenantContext
from app.services.audit import emit_audit

# ----------------------------------------------------------------------
# Rate limiters (per-process, same caveat as app/api/auth.py's limiters)
# ----------------------------------------------------------------------

_REGISTRATION_LIMITER = FixedWindowRateLimiter(
    max_attempts=5, window_seconds=3600,
)
_INVITATION_ACCEPT_LIMITER = FixedWindowRateLimiter(
    max_attempts=10, window_seconds=3600,
)

# Invitations are valid for 7 days unless overridden per-call (not exposed yet).
_INVITATION_TTL = timedelta(days=7)

# Role → owner-admin for self-registration approval. The matrix is
# intentionally narrow — public registration can produce ONLY the
# organisation owner.
_KIND_TO_OWNER_ROLE: dict[str, str] = {
    OrganizationKind.BUYER.value: MembershipRole.BUYER_OWNER_ADMIN.value,
    OrganizationKind.SUPPLIER.value: MembershipRole.SUPPLIER_OWNER_ADMIN.value,
}

# Mirrors ``_ROLE_KIND`` in app/api/admin.py. Duplicated here so this
# module does not reach into the admin router. A role IS in this map iff
# it is also in the matrix there — keep the two in sync.
_ROLE_KIND: dict[str, str] = {
    MembershipRole.PLATFORM_SUPER_ADMIN.value: OrganizationKind.PLATFORM.value,
    MembershipRole.SUPPORT_COORDINATION_ADMIN.value: OrganizationKind.PLATFORM.value,
    MembershipRole.BUYER_OWNER_ADMIN.value: OrganizationKind.BUYER.value,
    MembershipRole.PROCUREMENT_OFFICER.value: OrganizationKind.BUYER.value,
    MembershipRole.BUYER_APPROVER.value: OrganizationKind.BUYER.value,
    MembershipRole.SUPPLIER_OWNER_ADMIN.value: OrganizationKind.SUPPLIER.value,
    MembershipRole.SUPPLIER_QUOTATION_USER.value: OrganizationKind.SUPPLIER.value,
}

# Public registration cannot create Platform roles — enforced at schema layer.
_PUBLIC_REGISTRATION_KINDS = ("buyer", "supplier")


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _hash_invitation_token(token: str) -> str:
    """SHA-256 the plaintext invitation token for storage.

    Argon2id is intentional only for *user* passwords (interactive guess
    resistance). Invitation tokens are 32-byte CSPRNG values; SHA-256 is
    sufficient to tie a presented token to one stored row, and the DB
    check is constant per request.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


def _platform_tenant(actor: SessionUser) -> TenantContext:
    """Audit attribution for admin-triggered registration / invitation
    mutations that have no target buyer/supplier tenant yet (e.g. a
    rejection, where no org is ever created).
    """
    assert actor.current_org_id is not None  # dep guarantees
    return TenantContext(
        user_id=actor.user_id,
        organization_id=actor.current_org_id,
        organization_kind=OrganizationKind.PLATFORM.value,
        role=actor.role or MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )


def _target_tenant(actor: SessionUser, org: Organization) -> TenantContext:
    """Audit attribution for admin actions that DO have a target tenant
    (approve, invitation create)."""
    assert actor.user_id is not None
    return TenantContext(
        user_id=actor.user_id,
        organization_id=org.id,
        organization_kind=org.kind,
        role=actor.role or MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )


# ----------------------------------------------------------------------
# Schemas
# ----------------------------------------------------------------------


class RegistrationCreateRequest(BaseModel):
    """Public buyer/supplier self-registration payload.

    Platform roles and organization IDs are NOT accepted — they are not
    in the schema. ``extra='forbid'`` rejects any attempt to inject
    them.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["buyer", "supplier"]
    organization_name: str = Field(..., min_length=1, max_length=200)
    full_name: str = Field(..., min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=400)


class RegistrationSubmittedResponse(BaseModel):
    """Opaque success response. No ids, timestamps or user details leak."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["submitted"] = "submitted"
    message: str = (
        "Your registration has been received. A Platform Administrator will "
        "review it and contact you by email."
    )


class RegistrationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: str
    organization_name: str
    applicant_full_name: str
    applicant_email: str
    status: str
    rejection_reason: str | None
    submitted_at: datetime
    reviewed_at: datetime | None
    approved_organization_id: UUID | None
    approved_user_id: UUID | None


class RegistrationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RegistrationSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class RegistrationRejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=1, max_length=500)


class InvitationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    email: EmailStr
    role: Literal[
        "buyer_owner_admin",
        "procurement_officer",
        "buyer_approver",
        "supplier_owner_admin",
        "supplier_quotation_user",
    ]


class InvitationCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitation_id: UUID
    token: str  # plaintext — returned ONCE so admin can share with invitee
    expires_at: datetime
    organization_id: UUID
    email: str
    role: str


class InvitationPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    organization_name: str
    organization_kind: str
    email: str
    role: str
    expires_at: datetime


class InvitationAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=8, max_length=400)


class InvitationAcceptedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted"] = "accepted"
    organization_id: UUID
    user_id: UUID


# ----------------------------------------------------------------------
# Router objects
# ----------------------------------------------------------------------


public_router = APIRouter(tags=["registration"])
admin_router = APIRouter(prefix="/admin", tags=["admin-registration"])


_INVITE_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="invitation_not_found",
)
_REG_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="registration_not_found",
)


# ----------------------------------------------------------------------
# PUBLIC — /register
# ----------------------------------------------------------------------


@public_router.post(
    "/register",
    response_model=RegistrationSubmittedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_registration(
    payload: RegistrationCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> RegistrationSubmittedResponse:
    """Accept a self-registration. Always returns the SAME opaque body —
    whether the email is already pending, the org name is taken, or the
    row was inserted. This avoids email / org-name enumeration.

    Behaviour:
    - Hashes the password with Argon2id (same hasher as the user table).
    - Inserts an ``organization_registration`` row with ``status='pending'``.
    - Emits ``registration.submitted`` in the same transaction.
    - A duplicate (pending email or pending org-name+kind) is silently
      swallowed; the user sees the same success body.
    """
    client_ip = (request.client.host if request.client else None) or "unknown"
    if not _REGISTRATION_LIMITER.allow(f"register:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    email_norm = payload.email.strip().lower()
    org_name = payload.organization_name.strip()
    full_name = payload.full_name.strip()
    if not org_name or not full_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="required_field_missing",
        )

    # Schema literal rejects any other kind — defence in depth.
    if payload.kind not in _PUBLIC_REGISTRATION_KINDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="kind_not_allowed",
        )

    registration = OrganizationRegistration(
        kind=payload.kind,
        organization_name=org_name,
        applicant_full_name=full_name,
        applicant_email=email_norm,
        applicant_password_hash=hash_password(payload.password),
        status=RegistrationStatus.PENDING.value,
    )
    try:
        db.add(registration)
        db.flush()
        # Audit under the Platform tenant — the request has no tenant of
        # its own yet, and identity actions are Platform-scoped (Option A).
        platform_org = db.scalar(
            select(Organization).where(
                Organization.kind == OrganizationKind.PLATFORM.value,
                Organization.status == OrganizationStatus.ACTIVE.value,
            )
            .limit(1)
        )
        if platform_org is not None:
            emit_audit(
                db,
                tenant=TenantContext(
                    user_id=None,  # unauthenticated — no actor
                    organization_id=platform_org.id,
                    organization_kind=OrganizationKind.PLATFORM.value,
                    role=None,
                ),
                action="registration.submitted",
                entity_type="registration",
                entity_id=registration.id,
                metadata={"kind": payload.kind, "name": org_name},
                request_id=_rid(request),
            )
        db.commit()
    except IntegrityError:
        # Unique partial index on lower(email) WHERE status='pending'
        # (or on lower(org_name)+kind) — a duplicate pending request.
        # Collapse to the SAME opaque success to prevent enumeration.
        db.rollback()
    return RegistrationSubmittedResponse()


# ----------------------------------------------------------------------
# PUBLIC — /register/invitations/{token}
# ----------------------------------------------------------------------


def _load_valid_invitation(
    db: Session, token: str,
) -> OrganizationInvitation:
    token_hash = _hash_invitation_token(token)
    inv = db.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.token_hash == token_hash,
        )
    )
    if inv is None:
        raise _INVITE_NOT_FOUND
    if inv.used_at is not None:
        # Collapse "already used" into the same generic 404 so the
        # endpoint cannot be used to probe past invitations.
        raise _INVITE_NOT_FOUND
    if inv.expires_at <= _now_utc():
        raise _INVITE_NOT_FOUND
    return inv


@public_router.get(
    "/register/invitations/{token}",
    response_model=InvitationPreview,
)
def preview_invitation(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
) -> InvitationPreview:
    """Preview an invitation given the plaintext token. The response is
    the minimum the invitee needs to decide whether to accept —
    organization name/kind, email the invite was sent to, assigned role,
    and expiry. Any error collapses to a generic 404.
    """
    client_ip = (request.client.host if request.client else None) or "unknown"
    if not _INVITATION_ACCEPT_LIMITER.allow(f"invite:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    inv = _load_valid_invitation(db, token)
    org = db.get(Organization, inv.organization_id)
    if org is None or org.status != OrganizationStatus.ACTIVE.value:
        raise _INVITE_NOT_FOUND
    return InvitationPreview(
        organization_id=org.id,
        organization_name=org.name,
        organization_kind=org.kind,
        email=inv.email,
        role=inv.role,
        expires_at=inv.expires_at,
    )


@public_router.post(
    "/register/invitations/{token}/accept",
    response_model=InvitationAcceptedResponse,
)
def accept_invitation(
    token: str,
    payload: InvitationAcceptRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> InvitationAcceptedResponse:
    """Accept an invitation. Creates (or re-uses) the user account for
    the invitation's email, attaches a membership at the invited role,
    marks the invitation used, and emits ``invitation.accepted``. The
    invitee CANNOT change the organization or role — those are fixed on
    the invitation row.
    """
    client_ip = (request.client.host if request.client else None) or "unknown"
    if not _INVITATION_ACCEPT_LIMITER.allow(f"invite-accept:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    inv = _load_valid_invitation(db, token)
    org = db.get(Organization, inv.organization_id)
    if org is None or org.status != OrganizationStatus.ACTIVE.value:
        raise _INVITE_NOT_FOUND

    # Role↔kind matrix defence-in-depth.
    if _ROLE_KIND.get(inv.role) != org.kind:
        raise _INVITE_NOT_FOUND

    email_norm = inv.email.strip().lower()
    existing = db.scalar(
        select(User).where(func.lower(User.email) == email_norm)
    )
    if existing is None:
        user = User(
            email=email_norm,
            password_hash=hash_password(payload.password),
            status=UserStatus.ACTIVE.value,
        )
        db.add(user)
        db.flush()
    else:
        # The email already has a user — the invitation attaches them to
        # the new org. Password on the row is NOT changed (the admin
        # /password-reset path is the only way to rewrite an existing
        # password). ``full_name`` is not persisted on the User model, so
        # it is deliberately ignored here — the invitation flow is
        # membership-only for an already-existing account.
        user = existing
        if user.status != UserStatus.ACTIVE.value:
            raise _INVITE_NOT_FOUND

    # Composite PK (user, org); duplicate = 409 → already a member.
    try:
        db.add(OrganizationMembership(
            user_id=user.id, organization_id=org.id, role=inv.role,
        ))
        inv.used_at = _now_utc()
        emit_audit(
            db,
            tenant=TenantContext(
                user_id=user.id,
                organization_id=org.id,
                organization_kind=org.kind,
                role=inv.role,
            ),
            action="invitation.accepted",
            entity_type="user",
            entity_id=user.id,
            metadata={"role": inv.role, "kind": org.kind},
            request_id=_rid(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="membership_exists",
        )
    return InvitationAcceptedResponse(
        organization_id=org.id, user_id=user.id,
    )


# ----------------------------------------------------------------------
# ADMIN — /admin/registrations
# ----------------------------------------------------------------------


def _to_summary(r: OrganizationRegistration) -> RegistrationSummary:
    return RegistrationSummary(
        id=r.id,
        kind=r.kind,
        organization_name=r.organization_name,
        applicant_full_name=r.applicant_full_name,
        applicant_email=r.applicant_email,
        status=r.status,
        rejection_reason=r.rejection_reason,
        submitted_at=r.submitted_at,
        reviewed_at=r.reviewed_at,
        approved_organization_id=r.approved_organization_id,
        approved_user_id=r.approved_user_id,
    )


@admin_router.get(
    "/registrations", response_model=RegistrationListResponse,
)
def list_registrations(
    q: str | None = Query(None, max_length=200),
    kind: Literal["buyer", "supplier"] | None = Query(None),
    status_: Literal["pending", "approved", "rejected"] | None = Query(
        None, alias="status",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> RegistrationListResponse:
    base = select(OrganizationRegistration)
    if status_ is not None:
        base = base.where(OrganizationRegistration.status == status_)
    if kind is not None:
        base = base.where(OrganizationRegistration.kind == kind)
    if q:
        term = q.strip()
        if term:
            base = base.where(
                OrganizationRegistration.organization_name.ilike(f"%{term}%")
                | OrganizationRegistration.applicant_email.ilike(f"%{term}%")
            )
    total = int(
        db.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    rows = db.scalars(
        base.order_by(
            OrganizationRegistration.submitted_at.desc(),
            OrganizationRegistration.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return RegistrationListResponse(
        items=[_to_summary(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(ceil(total / page_size) if total else 0),
    )


@admin_router.get(
    "/registrations/{registration_id}", response_model=RegistrationSummary,
)
def get_registration(
    registration_id: UUID,
    db: Session = Depends(get_db),
) -> RegistrationSummary:
    r = db.get(OrganizationRegistration, registration_id)
    if r is None:
        raise _REG_NOT_FOUND
    return _to_summary(r)


@admin_router.post(
    "/registrations/{registration_id}/approve",
    response_model=RegistrationSummary,
)
def approve_registration(
    registration_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> RegistrationSummary:
    """Approve a pending registration: create the Organization (active),
    the User (active), the owner-admin Membership, stamp the request's
    status + FKs, and emit:
      * ``organization.created`` on the new org,
      * ``registration.approved`` on the Platform tenant,
      * ``membership.added`` on the new org.
    All inside one transaction.
    """
    r = db.get(OrganizationRegistration, registration_id)
    if r is None:
        raise _REG_NOT_FOUND
    if r.status != RegistrationStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="registration_not_pending",
        )
    if r.kind not in _PUBLIC_REGISTRATION_KINDS:
        # Shouldn't happen (CHECK + schema), but fail closed.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="kind_not_allowed",
        )

    owner_role = _KIND_TO_OWNER_ROLE[r.kind]

    # Pre-check: existing user with same email keeps that user; a hard
    # conflict (same email but DIFFERENT password_hash already) is fine
    # — we attach a membership to the existing user and discard the
    # registration's hash (the admin will communicate the discrepancy).
    email_norm = r.applicant_email.strip().lower()
    existing_user = db.scalar(
        select(User).where(func.lower(User.email) == email_norm)
    )

    try:
        org = Organization(
            kind=r.kind,
            name=r.organization_name,
            status=OrganizationStatus.ACTIVE.value,
        )
        db.add(org)
        db.flush()
        emit_audit(
            db, tenant=_target_tenant(actor, org),
            action="organization.created",
            entity_type="organization", entity_id=org.id,
            metadata={"name": org.name, "kind": org.kind,
                      "status": org.status},
            request_id=_rid(request),
        )

        if existing_user is None:
            user = User(
                email=email_norm,
                password_hash=r.applicant_password_hash,
                status=UserStatus.ACTIVE.value,
            )
            db.add(user)
            db.flush()
        else:
            user = existing_user

        db.add(OrganizationMembership(
            user_id=user.id, organization_id=org.id, role=owner_role,
        ))
        emit_audit(
            db, tenant=_target_tenant(actor, org),
            action="membership.added",
            entity_type="user", entity_id=user.id,
            metadata={"role": owner_role, "kind": org.kind},
            request_id=_rid(request),
        )

        r.status = RegistrationStatus.APPROVED.value
        r.reviewed_at = _now_utc()
        r.reviewed_by_user_id = actor.user_id
        r.approved_organization_id = org.id
        r.approved_user_id = user.id

        emit_audit(
            db, tenant=_platform_tenant(actor),
            action="registration.approved",
            entity_type="registration", entity_id=r.id,
            metadata={"kind": r.kind, "role": owner_role},
            request_id=_rid(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="organization_name_taken",
        )
    db.refresh(r)
    return _to_summary(r)


@admin_router.post(
    "/registrations/{registration_id}/reject",
    response_model=RegistrationSummary,
)
def reject_registration(
    registration_id: UUID,
    payload: RegistrationRejectRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> RegistrationSummary:
    """Reject a pending registration. No Organization or User is created.
    The rejection reason is kept on the row AND copied into the audit
    event metadata — short rejection reasons pass the audit allow-list
    check; a reason containing a blocked substring (``password``,
    ``token``, ``csrf``, …) causes the audit to fail-closed and the
    transaction to roll back with 400 ``reason_rejected``.
    """
    r = db.get(OrganizationRegistration, registration_id)
    if r is None:
        raise _REG_NOT_FOUND
    if r.status != RegistrationStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="registration_not_pending",
        )
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="reason_required",
        )

    r.status = RegistrationStatus.REJECTED.value
    r.reviewed_at = _now_utc()
    r.reviewed_by_user_id = actor.user_id
    r.rejection_reason = reason
    try:
        emit_audit(
            db, tenant=_platform_tenant(actor),
            action="registration.rejected",
            entity_type="registration", entity_id=r.id,
            metadata={"kind": r.kind, "reason": reason},
            request_id=_rid(request),
        )
        db.commit()
    except ValueError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reason_rejected",
        )
    db.refresh(r)
    return _to_summary(r)


# ----------------------------------------------------------------------
# ADMIN — /admin/invitations
# ----------------------------------------------------------------------


@admin_router.post(
    "/invitations",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    payload: InvitationCreateRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> InvitationCreateResponse:
    """Create an invitation bound to an existing organization + role.
    Generates a 32-byte CSPRNG token, stores ONLY its SHA-256 digest,
    returns the plaintext ONCE in the response body so the admin can
    send it to the invitee out-of-band.

    The role → kind matrix is enforced. Platform roles are refused at
    the schema layer (not in the Literal above).
    """
    org = db.get(Organization, payload.organization_id)
    if org is None or org.status != OrganizationStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="organization_not_found",
        )
    if _ROLE_KIND.get(payload.role) != org.kind:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="role_organization_kind_mismatch",
        )

    token = secrets.token_urlsafe(32)
    token_hash = _hash_invitation_token(token)
    expires_at = _now_utc() + _INVITATION_TTL

    inv = OrganizationInvitation(
        organization_id=org.id,
        email=payload.email.strip().lower(),
        role=payload.role,
        token_hash=token_hash,
        expires_at=expires_at,
        invited_by_user_id=actor.user_id,
    )
    db.add(inv)
    try:
        db.flush()
        emit_audit(
            db, tenant=_target_tenant(actor, org),
            action="invitation.created",
            entity_type="invitation", entity_id=inv.id,
            metadata={"role": payload.role, "kind": org.kind},
            request_id=_rid(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="invitation_token_collision",
        )
    return InvitationCreateResponse(
        invitation_id=inv.id,
        token=token,
        expires_at=expires_at,
        organization_id=org.id,
        email=inv.email,
        role=inv.role,
    )


__all__ = ["public_router", "admin_router"]
