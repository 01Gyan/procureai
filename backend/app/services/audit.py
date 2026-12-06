"""Central audit emitter (T31 Phase 3.6f-04).

Adds one ``AuditEvent`` row to the caller's existing SQLAlchemy session.
Does NOT commit — the caller's transaction owns both the business row
and the audit row, so a rollback drops both and a commit lands both.

Validation is fail-closed: a bad action, a key outside the allow-list,
a sensitive key/value, or metadata over 2 KiB raises ``ValueError``
BEFORE anything is added to the session.
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.security.tenant_auth import TenantContext

_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")

# Allow-list of top-level metadata keys. Everything else is refused.
_ALLOWED_META_KEYS: frozenset[str] = frozenset({
    "name", "status", "role", "reason", "before", "after",
    "count", "filename", "content_type", "kind",
})

# Defence-in-depth: these substrings MUST NOT appear in any metadata
# key or string value (case-insensitive), even inside a nested dict.
# The allow-list already blocks them, but a stray value typed by a
# future caller (e.g. {"reason": "password reset for u@x.test"}) is
# caught here too.
_FORBIDDEN_SUBSTR: tuple[str, ...] = (
    "password", "token", "cookie", "secret", "api_key", "apikey",
    "authorization", "bearer", "credential", "csrf", "private_key",
    "hash", "storage_ref",
)

_MAX_META_BYTES = 2048


def _check_action(action: str) -> None:
    if not _ACTION_RE.fullmatch(action):
        raise ValueError(f"audit action does not match noun.verb format: {action!r}")


def _scan_forbidden(value: Any) -> None:
    """Recursive substring check; raises on first hit."""
    if isinstance(value, str):
        low = value.lower()
        for bad in _FORBIDDEN_SUBSTR:
            if bad in low:
                raise ValueError(f"audit metadata contains forbidden substring {bad!r}")
    elif isinstance(value, dict):
        for k, v in value.items():
            _scan_forbidden(k)
            _scan_forbidden(v)
    elif isinstance(value, list):
        for v in value:
            _scan_forbidden(v)


def _check_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        raise ValueError("audit metadata must be a dict")
    for key in metadata:
        if not isinstance(key, str):
            raise ValueError(f"audit metadata keys must be strings: {key!r}")
        if key not in _ALLOWED_META_KEYS:
            raise ValueError(f"audit metadata key not in allow-list: {key!r}")
    _scan_forbidden(metadata)
    try:
        encoded = json.dumps(metadata, separators=(",", ":"), default=str).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"audit metadata not JSON-serialisable: {exc}") from exc
    if len(encoded) > _MAX_META_BYTES:
        raise ValueError(
            f"audit metadata exceeds {_MAX_META_BYTES}-byte limit ({len(encoded)} bytes)"
        )
    return metadata


def emit_audit(
    db: Session,
    *,
    tenant: TenantContext,
    action: str,
    entity_type: str,
    entity_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> AuditEvent:
    """Add one audit event to the caller's session (no commit).

    Raises ``ValueError`` on any validation failure before touching the
    session so the caller's transaction is never dirtied by a bad call.
    """
    _check_action(action)
    if not entity_type or not isinstance(entity_type, str):
        raise ValueError("audit entity_type must be a non-empty string")
    safe_meta = _check_metadata(metadata or {})
    event = AuditEvent(
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        actor_role=tenant.role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        event_metadata=safe_meta,
        request_id=request_id,
    )
    db.add(event)
    return event


__all__ = ["emit_audit"]
