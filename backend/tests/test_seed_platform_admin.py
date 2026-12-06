"""T31 MVP-3 Phase 3.5 — seed_platform_admin bootstrap tests.

Pure-function tests use the ``db_session`` savepoint fixture so nothing
reaches the real DB. Safety-gate tests exercise the CLI validation
helpers directly without spawning a subprocess (per Phase 3.5 rule:
never execute the actual CLI against any database from tests).
"""

from __future__ import annotations

import argparse
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from typing import Iterator

from sqlalchemy import delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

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
from app.security.passwords import hash_password, verify_password

from scripts.seed_platform_admin import (
    SafetyGateError,
    SeedError,
    SeedResult,
    _format_success,
    apply_safety_gates,
    enforce_password_policy,
    seed_platform_admin,
)

_VALID_PW = "CorrectHorse!Battery9"   # 21 chars, meets the 12-min policy
_ORG_NAME = "ProcureAI Platform"
_EMAIL = "admin@example.com"


# ---------- Autouse: hide Phase 3.5 pre-seeded Platform Admin rows -------
# The disposable ``procureai_t31_dryrun`` DB may already carry a committed
# Platform org + admin user + membership written by Phase 3.5's
# ``scripts.seed_platform_admin`` bootstrap. This file's tests assume a
# clean Platform state. The fixture hides those rows inside the per-test
# nested SAVEPOINT; the ``db_session`` fixture's outer transaction rolls
# everything back at teardown, so the committed rows are never modified.
# Only platform-scoped rows are touched — Buyer / Supplier data stays
# intact, and ``app_user`` is only deleted when its sole membership was
# the pre-seeded platform-super-admin link.


@pytest.fixture(autouse=True)
def _hide_pre_seeded_platform_rows(
    db_session: Session,
) -> Iterator[dict[str, list]]:
    admin_user_ids = list(db_session.scalars(
        select(OrganizationMembership.user_id)
        .join(
            Organization,
            OrganizationMembership.organization_id == Organization.id,
        )
        .where(Organization.kind == OrganizationKind.PLATFORM.value)
        .where(
            OrganizationMembership.role
            == MembershipRole.PLATFORM_SUPER_ADMIN.value
        )
    ).all())
    baseline_platform_org_ids = list(db_session.scalars(
        select(Organization.id).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    ).all())

    db_session.execute(
        delete(OrganizationMembership)
        .where(
            OrganizationMembership.role
            == MembershipRole.PLATFORM_SUPER_ADMIN.value
        )
        .where(
            OrganizationMembership.organization_id.in_(
                select(Organization.id).where(
                    Organization.kind == OrganizationKind.PLATFORM.value
                )
            )
        )
    )
    db_session.flush()

    for uid in admin_user_ids:
        remaining = db_session.scalar(
            select(OrganizationMembership)
            .where(OrganizationMembership.user_id == uid)
            .limit(1)
        )
        if remaining is None:
            db_session.execute(delete(User).where(User.id == uid))
    db_session.flush()

    db_session.execute(
        delete(Organization).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    )
    db_session.flush()
    # Exposed so tests that explicitly rollback the savepoint (restoring
    # the committed baseline) can distinguish baseline rows from new rows
    # the aborted test body may have created.
    yield {
        "org_ids": baseline_platform_org_ids,
        "user_ids": admin_user_ids,
    }


# ---------- Helpers --------------------------------------------------------


def _args_for(**overrides) -> argparse.Namespace:
    base = {
        "confirm_target_db": True,
        "expected_database": "procureai_t31_dryrun",
        "expected_host": None,
        "expected_port": None,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


# ---------- 1. Successful bootstrap ----------------------------------------


def test_1_successful_bootstrap(db_session: Session) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    assert isinstance(result, SeedResult)
    assert result.noop is False
    assert result.email == _EMAIL
    assert result.role == MembershipRole.PLATFORM_SUPER_ADMIN.value

    org = db_session.get(Organization, result.org_id)
    assert org is not None
    assert org.name == _ORG_NAME


# ---------- 2. Correct organization kind + status --------------------------


def test_2_organization_kind_and_status(db_session: Session) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    org = db_session.get(Organization, result.org_id)
    assert org.kind == OrganizationKind.PLATFORM.value
    assert org.status == OrganizationStatus.ACTIVE.value


# ---------- 3. Correct user status -----------------------------------------


def test_3_user_status_active(db_session: Session) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    user = db_session.get(User, result.user_id)
    assert user.status == UserStatus.ACTIVE.value
    assert user.email == _EMAIL


# ---------- 4. Correct membership + role -----------------------------------


def test_4_membership_role_platform_super_admin(db_session: Session) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    m = db_session.get(
        OrganizationMembership, (result.user_id, result.org_id),
    )
    assert m is not None
    assert m.role == MembershipRole.PLATFORM_SUPER_ADMIN.value


# ---------- 5. Argon2id hash is stored, verifies -------------------------


def test_5_password_stored_as_argon2id_hash(db_session: Session) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    user = db_session.get(User, result.user_id)
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(_VALID_PW, user.password_hash) is True
    assert verify_password("wrong", user.password_hash) is False


# ---------- 6. Minimum password length -------------------------------------


def test_6_minimum_password_length(db_session: Session) -> None:
    # Default minimum is 5 characters.
    with pytest.raises(SeedError, match="at least 5"):
        seed_platform_admin(db_session, _EMAIL, "abcd", _ORG_NAME)
    with pytest.raises(SeedError, match="at least 5"):
        enforce_password_policy("x" * 4)
    # Exactly 5 and 6 characters are accepted by the policy helper.
    enforce_password_policy("x" * 5)
    enforce_password_policy("x" * 6)
    # The helper still honours a caller-supplied higher minimum.
    with pytest.raises(SeedError, match="at least 10"):
        enforce_password_policy("x" * 9, min_length=10)


# ---------- 7. Invalid email -----------------------------------------------


@pytest.mark.parametrize("bad", ["", "   ", "not-an-email", "no@tld"])
def test_7_invalid_email_rejected(db_session: Session, bad: str) -> None:
    with pytest.raises(SeedError):
        seed_platform_admin(db_session, bad, _VALID_PW, _ORG_NAME)


# ---------- 8. Duplicate bootstrap is an idempotent no-op ------------------


def test_8_duplicate_bootstrap_is_noop(db_session: Session) -> None:
    first = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    assert first.noop is False

    second = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    assert second.noop is True
    assert second.user_id == first.user_id
    assert second.org_id == first.org_id

    # Still exactly one org / user / membership.
    assert db_session.scalar(
        select(Organization).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    ) is not None
    user_rows = db_session.scalars(
        select(User).where(User.email == _EMAIL)
    ).all()
    assert len(user_rows) == 1


# ---------- 9. Partial / conflicting state → fail --------------------------


def test_9a_partial_platform_org_without_admin(db_session: Session) -> None:
    db_session.add(Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=_ORG_NAME,
        status=OrganizationStatus.ACTIVE.value,
    ))
    db_session.flush()
    with pytest.raises(SeedError, match="partial state"):
        seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)


def test_9b_different_admin_already_exists(db_session: Session) -> None:
    other_user = User(
        email="other@example.com",
        password_hash=hash_password(_VALID_PW),
        status=UserStatus.ACTIVE.value,
    )
    org = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=_ORG_NAME,
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add_all([other_user, org])
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=other_user.id,
        organization_id=org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    ))
    db_session.flush()
    with pytest.raises(SeedError, match="different platform super admin"):
        seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)


def test_9c_email_collision_non_platform(db_session: Session) -> None:
    # Same email already used, but on a non-platform org — refuse rather
    # than reassign or silently escalate.
    buyer = Organization(
        kind=OrganizationKind.BUYER.value,
        name="Acme Buyer",
        status=OrganizationStatus.ACTIVE.value,
    )
    user = User(
        email=_EMAIL,
        password_hash=hash_password(_VALID_PW),
        status=UserStatus.ACTIVE.value,
    )
    db_session.add_all([buyer, user])
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id,
        organization_id=buyer.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()
    with pytest.raises(SeedError, match="refusing to reassign"):
        seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)


# ---------- 10. Transaction rollback on mid-run failure --------------------


def test_10_rollback_leaves_nothing_behind(
    db_session: Session,
    _hide_pre_seeded_platform_rows: dict[str, list],
) -> None:
    # Force the second db.add (user) to blow up after the org has been
    # flushed. The caller is expected to rollback; verify that after
    # rollback, NO new org or user was left behind by the aborted seed.
    # The explicit rollback unwinds the savepoint — restoring any
    # committed Phase 3.5 baseline rows the autouse fixture had hidden —
    # so we exclude those baseline ids from the "leaked rows" check
    # instead of asserting an absolute zero.
    original_hash_password = hash_password

    def exploding(password):  # noqa: ARG001
        raise RuntimeError("simulated failure mid-bootstrap")

    with patch("scripts.seed_platform_admin.hash_password", side_effect=exploding):
        with pytest.raises(RuntimeError, match="simulated failure"):
            seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    db_session.rollback()

    baseline_org_ids = _hide_pre_seeded_platform_rows["org_ids"]
    baseline_user_ids = _hide_pre_seeded_platform_rows["user_ids"]

    org_q = select(Organization).where(Organization.name == _ORG_NAME)
    if baseline_org_ids:
        org_q = org_q.where(Organization.id.notin_(baseline_org_ids))
    leaked_orgs = db_session.scalars(org_q).all()
    assert leaked_orgs == [], (
        f"aborted bootstrap left {len(leaked_orgs)} organization row(s) behind"
    )

    user_q = select(User).where(User.email == _EMAIL)
    if baseline_user_ids:
        user_q = user_q.where(User.id.notin_(baseline_user_ids))
    leaked_users = db_session.scalars(user_q).all()
    assert leaked_users == [], (
        f"aborted bootstrap left {len(leaked_users)} user row(s) behind"
    )

    # Hash helper is intact after the patch exits.
    assert original_hash_password is hash_password


# ---------- 11. Safety gate: wrong database name rejected ------------------


def test_11_wrong_database_rejected() -> None:
    args = _args_for(expected_database="not-the-real-one")
    url = make_url("postgresql+psycopg://u:p@127.0.0.1:5544/procureai_t31_dryrun")
    with pytest.raises(SafetyGateError, match="points at"):
        apply_safety_gates(args, url)


def test_11b_procureai_is_now_allowed_target() -> None:
    # Under the single-database policy ``procureai`` is the one and only
    # target. The hard-block gate is empty; every OTHER gate still fires,
    # which is covered by the surrounding tests in this file.
    from scripts.seed_platform_admin import _HARD_BLOCKED_DB_NAMES

    assert "procureai" not in _HARD_BLOCKED_DB_NAMES
    args = _args_for(
        expected_database="procureai",
        expected_host="127.0.0.1",
        expected_port=5433,
    )
    url = make_url("postgresql+psycopg://u:p@127.0.0.1:5433/procureai")
    apply_safety_gates(args, url)  # must not raise


def test_11c_non_postgres_scheme_rejected() -> None:
    args = _args_for(expected_database="anything")
    url = make_url("sqlite:///tmp.db")
    with pytest.raises(SafetyGateError, match="unsupported DATABASE_URL scheme"):
        apply_safety_gates(args, url)


def test_11d_host_port_mismatch_rejected() -> None:
    url = make_url("postgresql+psycopg://u:p@localhost:5432/procureai_t31_dryrun")
    args = _args_for(expected_host="127.0.0.1", expected_port=5544)
    with pytest.raises(SafetyGateError, match="host"):
        apply_safety_gates(args, url)


def test_11e_happy_path_safety_gate() -> None:
    """Positive control — no SystemExit on the intended target."""
    url = make_url("postgresql+psycopg://u:p@127.0.0.1:5544/procureai_t31_dryrun")
    args = _args_for(expected_host="127.0.0.1", expected_port=5544)
    apply_safety_gates(args, url)   # must not raise


# ---------- 12. Missing --confirm-target-db argparse rejection ------------


def test_12_missing_confirm_flag_exits_with_argparse_error() -> None:
    from scripts.seed_platform_admin import _build_parser

    parser = _build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--expected-database", "procureai_t31_dryrun"])
    assert exc.value.code == 2


# ---------- 13. No password or hash in output ------------------------------


def test_13_success_output_contains_no_secrets(
    db_session: Session, capsys,
) -> None:
    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)
    user = db_session.get(User, result.user_id)

    print(_format_success(result))
    captured = capsys.readouterr()
    combined = captured.out + captured.err

    assert _VALID_PW not in combined
    assert "$argon2id$" not in combined
    assert user.password_hash not in combined
    # Positive controls: safe values are included.
    assert str(result.org_id) in combined
    assert _EMAIL in combined
    assert MembershipRole.PLATFORM_SUPER_ADMIN.value in combined


# ---------- 14. Organization login round-trip via /auth/login/org ----------


def test_14_login_org_round_trip_with_seeded_account(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    # Reset the Phase 3.4 rate limiter — shared module-level state.
    from app.api.auth import _LOGIN_RATE_LIMITER
    _LOGIN_RATE_LIMITER._state.clear()

    result = seed_platform_admin(db_session, _EMAIL, _VALID_PW, _ORG_NAME)

    resp = anonymous_client.post(
        "/auth/login/org",
        json={
            "email": _EMAIL,
            "password": _VALID_PW,
            "organization_id": str(result.org_id),
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json().get("csrf_token")

    # Verify V2 claims via /auth/me and the parsed cookie.
    from app.auth import SESSION_COOKIE, _read_session
    from app.config import get_settings

    cookie = anonymous_client.cookies.get(SESSION_COOKIE)
    settings = get_settings()
    parsed = _read_session(
        settings.procureai_session_secret,
        cookie,
        settings.procureai_session_ttl_seconds,
    )
    assert parsed is not None
    assert parsed.legacy_mode is False
    assert parsed.user_id == result.user_id
    assert parsed.current_org_id == result.org_id
    assert parsed.role == MembershipRole.PLATFORM_SUPER_ADMIN.value
    assert parsed.username == _EMAIL
