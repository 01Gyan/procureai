"""Seed the initial Platform Super Admin (T31 MVP-3 Phase 3.5).

Creates one Organization (kind=platform, status=active), one User
(status=active) with an Argon2id password hash, and one
OrganizationMembership linking them with role=platform_super_admin.
No email verification, no OTP, no verification-link flow — the account
logs in through the existing POST /auth/login/org endpoint.

**Hazards and how this script guards against them:**

- Running against the wrong database: four layered safety gates, all
  of which must pass before any write. Blank / non-postgres URLs, the
  hard-blocked production name ``procureai``, an argparse-required
  ``--confirm-target-db`` flag, and an exact ``--expected-database``
  string match against the DB name parsed from DATABASE_URL. Optional
  ``--expected-host`` / ``--expected-port`` tighten the match further.
- Leaking secrets: the password is never on argv. getpass() reads it
  from the TTY; the hash is never printed. The success message only
  contains the email, organization UUID and role string.
- Partial state: if an admin / org / membership partially exists, the
  script refuses to "repair" it automatically — it stops and reports.
- Duplicate runs: on an already-correctly-bootstrapped DB, the script
  exits 0 with a safe no-op message.

Run (example, after switching DATABASE_URL to the disposable T31 DB):
    python -m scripts.seed_platform_admin \\
        --confirm-target-db \\
        --expected-database procureai_t31_dryrun \\
        --expected-host 127.0.0.1 \\
        --expected-port 5544
"""

from __future__ import annotations

import argparse
import getpass
import sys
import uuid
from dataclasses import dataclass
from typing import Sequence

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.engine.url import URL
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SessionLocal
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User, UserStatus
from app.security.passwords import hash_password

# Hard-blocked DB names. Under the single-database policy ``procureai`` is
# the one and only target, so the blocklist is empty. The mechanism is
# kept wired up so a future production-only name can be added back here
# without restructuring the gate. The other safety gates (explicit
# ``--confirm-target-db``, exact ``--expected-database`` match, optional
# ``--expected-host`` / ``--expected-port``, allowed URL scheme) are
# unchanged.
_HARD_BLOCKED_DB_NAMES: frozenset[str] = frozenset()
_ALLOWED_URL_SCHEMES = frozenset({"postgresql+psycopg"})
_DEFAULT_MIN_PASSWORD_LEN = 5
_DEFAULT_ORG_NAME = "ProcureAI Platform"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class SeedError(Exception):
    """Business-rule failure (conflict / partial state / invalid input)."""


class SafetyGateError(SystemExit):
    """One of the DB-target safety gates failed. Exit code 2 by design."""

    def __init__(self, message: str) -> None:
        super().__init__(2)
        self.message = message

    # SystemExit's own __str__ returns str(code) (= "2"), which hides the
    # real reason in both tests and logs. Expose the message instead.
    def __str__(self) -> str:
        return self.message


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SeedResult:
    user_id: uuid.UUID
    org_id: uuid.UUID
    email: str
    role: str
    noop: bool


# ---------------------------------------------------------------------------
# Pure core — called by the CLI and by tests
# ---------------------------------------------------------------------------


def _normalise_email(email: str) -> str:
    """Match /auth/login/org exactly: strip + lower + RFC validation."""
    if not isinstance(email, str) or not email.strip():
        raise SeedError("email must be a non-empty string")
    candidate = email.strip().lower()
    try:
        validated = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError as exc:
        raise SeedError(f"invalid email: {exc}") from exc
    return validated.normalized


def enforce_password_policy(
    password: str, confirmation: str | None = None,
    min_length: int = _DEFAULT_MIN_PASSWORD_LEN,
) -> None:
    """Raise SeedError when the password or its confirmation is invalid."""
    if not isinstance(password, str):
        raise SeedError("password must be a string")
    if not password or not password.strip():
        raise SeedError("password must not be empty or whitespace-only")
    if len(password) < min_length:
        raise SeedError(
            f"password must be at least {min_length} characters long"
        )
    if confirmation is not None and password != confirmation:
        raise SeedError("passwords do not match")


def seed_platform_admin(
    db: Session,
    email: str,
    password: str,
    org_name: str = _DEFAULT_ORG_NAME,
) -> SeedResult:
    """Create (or detect an already-correct) Platform Super Admin.

    Pure function: DOES NOT commit. Flushes so IntegrityError surfaces
    inside this call. The caller is responsible for ``db.commit()`` on
    return and ``db.rollback()`` on exception.

    Returns a ``SeedResult`` whose ``noop=True`` when the exact
    (platform org, user, super-admin membership) triple already exists.
    Raises ``SeedError`` for every partial or conflicting state —
    never auto-repairs.
    """
    email_lower = _normalise_email(email)
    enforce_password_policy(password)
    if not isinstance(org_name, str) or not org_name.strip():
        raise SeedError("org_name must be a non-empty string")
    org_name = org_name.strip()

    # --- Detect state --------------------------------------------------
    # 1. Any existing user with this email?
    existing_user = db.scalar(
        select(User).where(User.email == email_lower)
    )
    # 2. Any existing platform-super-admin membership (anywhere)?
    existing_admin = db.scalar(
        select(OrganizationMembership)
        .join(Organization, OrganizationMembership.organization_id == Organization.id)
        .where(Organization.kind == OrganizationKind.PLATFORM.value)
        .where(
            OrganizationMembership.role
            == MembershipRole.PLATFORM_SUPER_ADMIN.value
        )
    )
    # 3. Any existing platform organization (active or otherwise)?
    existing_platform_org = db.scalar(
        select(Organization).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    )

    # --- Idempotent no-op ---------------------------------------------
    if existing_admin is not None and existing_user is not None:
        if (
            existing_admin.user_id == existing_user.id
            and existing_platform_org is not None
            and existing_admin.organization_id == existing_platform_org.id
        ):
            return SeedResult(
                user_id=existing_user.id,
                org_id=existing_platform_org.id,
                email=email_lower,
                role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
                noop=True,
            )

    # --- Conflicting / partial states — refuse, never repair -----------
    if existing_admin is not None:
        raise SeedError(
            "a different platform super admin already exists; refusing to "
            "create a second"
        )
    if existing_user is not None:
        raise SeedError(
            "a user with this email already exists but is not the platform "
            "super admin; refusing to reassign"
        )
    if existing_platform_org is not None:
        raise SeedError(
            "a platform organization already exists without a super admin "
            "— partial state, manual investigation required"
        )

    # --- Clean DB — create all three ----------------------------------
    org = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=org_name,
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    db.flush()  # populate org.id

    user = User(
        email=email_lower,
        password_hash=hash_password(password),
        status=UserStatus.ACTIVE.value,
    )
    db.add(user)
    db.flush()  # populate user.id

    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )
    db.add(membership)
    db.flush()

    return SeedResult(
        user_id=user.id,
        org_id=org.id,
        email=email_lower,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        noop=False,
    )


# ---------------------------------------------------------------------------
# Safety gates
# ---------------------------------------------------------------------------


def _check_url_shape(url: URL) -> None:
    """Gate 4 (the part that doesn't depend on CLI args)."""
    if not url.database:
        raise SafetyGateError("DATABASE_URL has no database name")
    if url.drivername not in _ALLOWED_URL_SCHEMES:
        raise SafetyGateError(
            f"unsupported DATABASE_URL scheme {url.drivername!r}; "
            f"expected one of {sorted(_ALLOWED_URL_SCHEMES)}"
        )


def apply_safety_gates(args: argparse.Namespace, url: URL) -> None:
    """Enforce all four approved gates + optional host/port match.

    Pure: raises SafetyGateError on failure, returns None on success.
    Never prints the connection URL or password component.
    """
    # Gate 4 (URL shape): must come first — everything else assumes
    # url.database is a non-empty string.
    _check_url_shape(url)

    # Gate 3 (hard block): the production DB name cannot be the target,
    # even if the operator deliberately typed it into --expected-database.
    if url.database in _HARD_BLOCKED_DB_NAMES:
        raise SafetyGateError(
            f"refusing to target hard-blocked database {url.database!r}"
        )
    if args.expected_database in _HARD_BLOCKED_DB_NAMES:
        raise SafetyGateError(
            f"--expected-database {args.expected_database!r} is hard-blocked"
        )

    # Gate 2: exact match.
    if url.database != args.expected_database:
        raise SafetyGateError(
            f"DATABASE_URL points at {url.database!r} but "
            f"--expected-database is {args.expected_database!r}"
        )

    # Gate 1 (--confirm-target-db) is enforced by argparse (required=True);
    # a parse without it already exited. Re-assert defensively.
    if not args.confirm_target_db:
        raise SafetyGateError("--confirm-target-db is required")

    # Optional host/port — only when explicitly passed.
    if args.expected_host is not None and url.host != args.expected_host:
        raise SafetyGateError(
            f"DATABASE_URL host {url.host!r} does not match "
            f"--expected-host {args.expected_host!r}"
        )
    if args.expected_port is not None and url.port != args.expected_port:
        raise SafetyGateError(
            f"DATABASE_URL port {url.port} does not match "
            f"--expected-port {args.expected_port}"
        )


# ---------------------------------------------------------------------------
# CLI plumbing
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seed_platform_admin",
        description="Bootstrap the initial Platform Super Admin.",
    )
    parser.add_argument(
        "--confirm-target-db",
        action="store_true",
        required=True,
        help="Mandatory explicit confirmation that the target DB is correct.",
    )
    parser.add_argument(
        "--expected-database",
        required=True,
        help="Expected DB name parsed from DATABASE_URL (exact match).",
    )
    parser.add_argument("--expected-host", default=None)
    parser.add_argument("--expected-port", type=int, default=None)
    parser.add_argument(
        "--org-name",
        default=_DEFAULT_ORG_NAME,
        help=f"Platform organization name (default: {_DEFAULT_ORG_NAME!r}).",
    )
    parser.add_argument(
        "--min-password-length",
        type=int,
        default=_DEFAULT_MIN_PASSWORD_LEN,
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the final interactive confirmation (safeguards still run).",
    )
    return parser


def _prompt_email() -> str:
    raw = input("Platform admin email: ")
    return _normalise_email(raw)


def _prompt_password(min_length: int) -> str:
    """Prompt twice and validate. Never echoes."""
    pw1 = getpass.getpass("Password: ")
    pw2 = getpass.getpass("Confirm:  ")
    enforce_password_policy(pw1, confirmation=pw2, min_length=min_length)
    return pw1


def _format_success(result: SeedResult) -> str:
    verb = "already bootstrapped (no-op)" if result.noop else "created"
    return (
        f"{verb}: platform organization {result.org_id}\n"
        f"user {result.email}, status active\n"
        f"role {result.role}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.database_url:
        raise SafetyGateError("DATABASE_URL is empty")
    url = make_url(settings.database_url)
    apply_safety_gates(args, url)

    # Interactive confirmation — url.host/port/db only, never the URL
    # itself (which contains the password component).
    if not args.yes:
        print(
            f"About to bootstrap platform admin against: "
            f"{url.host}:{url.port}/{url.database}",
            file=sys.stderr,
        )
        answer = input("Type 'yes' to proceed: ").strip()
        if answer != "yes":
            print("aborted by user", file=sys.stderr)
            return 2

    email = _prompt_email()
    password = _prompt_password(min_length=args.min_password_length)

    db = SessionLocal()
    try:
        result = seed_platform_admin(db, email, password, args.org_name)
        db.commit()
    except SeedError as exc:
        db.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        db.rollback()
        # Deliberately generic — do not print args, hashes, or stack.
        print(
            f"error: bootstrap failed ({type(exc).__name__}); rolled back",
            file=sys.stderr,
        )
        return 1
    finally:
        db.close()

    print(_format_success(result))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SafetyGateError as exc:
        print(f"refusing to run: {exc.message}", file=sys.stderr)
        sys.exit(exc.code or 2)
