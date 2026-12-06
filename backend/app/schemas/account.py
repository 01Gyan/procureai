"""Buyer account & organization — profile read + safe self-rename.

Account-level (not project-scoped) views built from the organization and
membership tables that already exist. No internal user/org UUID, password
hash, token or session field is ever exposed.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AccountOrganizationOut(BaseModel):
    display_id: str | None = None
    name: str
    kind: str
    status: str
    created_at: datetime
    member_count: int
    can_edit: bool  # true only for the buyer_owner_admin role


class AccountProfileOut(BaseModel):
    display_id: str | None = None
    email: str
    role: str
    status: str
    organization: AccountOrganizationOut


class OrganizationRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
