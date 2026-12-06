"""Global Entity Display IDs — human-readable identifiers (ORG-0001, …).

Every covered entity keeps its UUID primary key untouched; the display ID is a
*separate* column. Numbering is **global per entity type across the whole
platform** (never per-tenant), so two organizations in different tenants still
draw ``ORG-0001`` then ``ORG-0002`` from one shared counter.

Allocation uses a native **PostgreSQL sequence** per entity type via
``nextval()`` — an atomic, concurrency-safe counter. We deliberately never use
``MAX(display_id)+1`` or any application-level counter: both race under
concurrent inserts and can mint duplicates. A unique index on each column is the
final backstop.

Assignment is automatic: a ``before_insert`` mapper event allocates the ID for
any covered model that does not already carry one, so every creation path (REST,
admin, registration, seed scripts, future workers) is covered without editing
each call site. Display IDs are immutable once set — see ``DisplayIdMixin``.

NOTE (staging): the columns, sequences and indexes live in Alembic migration
``20261208_0014_display_ids``. Until that migration is applied these model
attributes have no backing column, so the app must not be run against a
pre-0014 database.
"""

from __future__ import annotations

from sqlalchemy import event, text

#: table name -> (prefix, global sequence name). One independent sequence each.
DISPLAY_ID_ENTITIES: dict[str, tuple[str, str]] = {
    "organization": ("ORG", "organization_display_id_seq"),
    "app_user": ("USR", "app_user_display_id_seq"),
    "project": ("PRJ", "project_display_id_seq"),
    "supplier": ("SUP", "supplier_display_id_seq"),
    "document": ("DOC", "document_display_id_seq"),
}

#: minimum zero-padding width; numbers past 9999 keep growing (DOC-12345).
_PAD = 4


class DisplayIdError(RuntimeError):
    """Raised when a display ID cannot be allocated or formatted."""


def format_display_id(prefix: str, number: int) -> str:
    """Render ``prefix`` + zero-padded ``number`` (1 -> 'ORG-0001')."""
    if not prefix or number < 1:
        raise DisplayIdError(f"invalid display id: prefix={prefix!r} number={number}")
    return f"{prefix}-{number:0{_PAD}d}"


def allocate_display_id(connection, table_name: str) -> str:
    """Draw the next global display ID for ``table_name`` from its sequence.

    ``nextval()`` is atomic, so concurrent callers never collide. ``connection``
    is any SQLAlchemy Connection (the one the flush is running on).
    """
    try:
        prefix, sequence = DISPLAY_ID_ENTITIES[table_name]
    except KeyError:
        raise DisplayIdError(f"no display-id sequence registered for {table_name!r}") from None
    # The sequence name is an internal constant (never user input), so direct
    # interpolation here carries no injection risk.
    number = connection.execute(text(f"SELECT nextval('{sequence}')")).scalar()
    if number is None:
        raise DisplayIdError(f"nextval returned NULL for {sequence}")
    return format_display_id(prefix, int(number))


def assign_display_id(mapper, connection, target) -> None:  # noqa: ARG001 (event signature)
    """``before_insert`` hook: allocate an ID if the row doesn't carry one."""
    if getattr(target, "display_id", None) is None:
        target.display_id = allocate_display_id(connection, target.__tablename__)


_registered = False


def register_display_id_events() -> None:
    """Attach the allocation hook to every covered model (idempotent)."""
    global _registered
    if _registered:
        return
    # Imported lazily to avoid a models <-> services import cycle.
    from app.models import Document, Organization, Project, Supplier, User

    for model in (Organization, User, Project, Supplier, Document):
        event.listen(model, "before_insert", assign_display_id)
    _registered = True
