"""T31 MVP-3 Phase 3.3 — V1/V2 session parser unit tests.

Pure unit tests against ``app.auth`` primitives. No FastAPI client, no
DB, no fixtures. Also covers the V2 rejection behaviour at the
``require_session`` dependency level (V1-only) vs ``require_any_session``
(both).
"""

from __future__ import annotations

import base64
import json
import time
import uuid

import pytest
from fastapi import HTTPException

from app.auth import (
    SESSION_COOKIE,
    SessionUser,
    _b64url,
    _b64url_decode,
    _issue_session,
    _issue_session_v2,
    _read_session,
    _sign,
    csrf_token_for,
    require_any_session,
    require_legacy_v1_session,
    require_session,
)
from app.models.organization_membership import MembershipRole

SECRET = "unit-test-secret"
TTL = 28800  # 8h
OTHER_SECRET = "different-secret"


# ---------- Helpers --------------------------------------------------------


class _Req:
    """Stand-in for fastapi.Request covering only the attributes
    ``require_session`` / ``require_any_session`` actually read."""

    def __init__(self, cookies: dict[str, str] | None = None) -> None:
        self.cookies = cookies or {}


class _Settings:
    procureai_session_secret = SECRET
    procureai_session_ttl_seconds = TTL


def _v2_cookie(**overrides) -> str:
    cookie, _csrf, _iat = _issue_session_v2(
        SECRET,
        user_id=overrides.pop("user_id", uuid.uuid4()),
        current_org_id=overrides.pop("current_org_id", uuid.uuid4()),
        role=overrides.pop("role", MembershipRole.PROCUREMENT_OFFICER.value),
        username=overrides.pop("username", "proc@example.com"),
    )
    return cookie


def _make_custom_v2_cookie(payload_obj: dict) -> str:
    """Build a V2-looking cookie from an arbitrary dict so tests can
    probe missing / extra / malformed claims."""
    body = json.dumps(payload_obj, separators=(",", ":"), sort_keys=True).encode()
    payload = bytes([0x02]) + body
    sig = _sign(SECRET, payload)
    return f"{_b64url(payload)}.{_b64url(sig)}"


# ---------- V1 regression (no behaviour change) ----------------------------


def test_v1_cookie_round_trips_and_sets_legacy_true():
    cookie, csrf, iat = _issue_session(SECRET, "alice")
    user = _read_session(SECRET, cookie, TTL, now=iat + 1)
    assert isinstance(user, SessionUser)
    assert user.username == "alice"
    assert user.issued_at == iat
    assert user.legacy_mode is True
    assert user.user_id is None
    assert user.current_org_id is None
    assert user.role is None
    # CSRF derivation stable.
    assert csrf_token_for(SECRET, user.nonce) == csrf


def test_v1_tampered_signature_rejected():
    cookie, _, _ = _issue_session(SECRET, "alice")
    body, sig = cookie.split(".", 1)
    assert _read_session(SECRET, f"{body}.{sig}xx", TTL) is None


def test_v1_expired_cookie_rejected():
    cookie, _, iat = _issue_session(SECRET, "alice")
    assert _read_session(SECRET, cookie, TTL, now=iat + TTL + 1) is None


def test_v1_future_iat_rejected():
    cookie, _, iat = _issue_session(SECRET, "alice")
    # Simulate clock going backwards: `now < iat` must reject.
    assert _read_session(SECRET, cookie, TTL, now=iat - 10) is None


def test_v1_wrong_secret_rejected():
    cookie, _, _ = _issue_session(SECRET, "alice")
    assert _read_session(OTHER_SECRET, cookie, TTL) is None


def test_v1_garbage_cookie_values_rejected():
    for bad in ("", "no-dot-here", ".", "x.", ".x", "a.b.c.d"):
        assert _read_session(SECRET, bad, TTL) is None


# ---------- V2 happy path --------------------------------------------------


def test_v2_cookie_round_trips_and_sets_legacy_false():
    uid = uuid.uuid4()
    oid = uuid.uuid4()
    cookie, csrf, iat = _issue_session_v2(
        SECRET,
        user_id=uid,
        current_org_id=oid,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
        username="owner@example.com",
    )
    user = _read_session(SECRET, cookie, TTL, now=iat + 1)
    assert isinstance(user, SessionUser)
    assert user.legacy_mode is False
    assert user.user_id == uid
    assert user.current_org_id == oid
    assert user.role == MembershipRole.BUYER_OWNER_ADMIN.value
    assert user.username == "owner@example.com"
    assert user.issued_at == iat
    # CSRF derivation unchanged — still a function of the nonce only.
    assert csrf_token_for(SECRET, user.nonce) == csrf


def test_v2_all_seven_roles_accepted():
    for role in MembershipRole:
        cookie, _csrf, iat = _issue_session_v2(
            SECRET,
            user_id=uuid.uuid4(),
            current_org_id=uuid.uuid4(),
            role=role.value,
            username="x@example.com",
        )
        user = _read_session(SECRET, cookie, TTL, now=iat + 1)
        assert user is not None and user.role == role.value


def test_v2_issue_rejects_unknown_role():
    with pytest.raises(ValueError):
        _issue_session_v2(
            SECRET,
            user_id=uuid.uuid4(),
            current_org_id=uuid.uuid4(),
            role="root",  # not in MembershipRole
            username="x@example.com",
        )


# ---------- V2 negatives --------------------------------------------------


def test_v2_tampered_signature_rejected():
    cookie = _v2_cookie()
    body, sig = cookie.split(".", 1)
    # Flip one char in the signature (stays b64url-valid).
    bad_sig = ("A" if sig[0] != "A" else "B") + sig[1:]
    assert _read_session(SECRET, f"{body}.{bad_sig}", TTL) is None


def test_v2_tampered_payload_rejected():
    cookie = _v2_cookie()
    body, sig = cookie.split(".", 1)
    # Decode, flip one byte inside the JSON, re-encode — signature won't match.
    raw = bytearray(_b64url_decode(body))
    raw[-1] ^= 0x01
    tampered = f"{_b64url(bytes(raw))}.{sig}"
    assert _read_session(SECRET, tampered, TTL) is None


def test_v2_wrong_secret_rejected():
    cookie = _v2_cookie()
    assert _read_session(OTHER_SECRET, cookie, TTL) is None


def test_v2_expired_rejected():
    uid = uuid.uuid4()
    cookie, _csrf, iat = _issue_session_v2(
        SECRET, user_id=uid, current_org_id=uuid.uuid4(),
        role=MembershipRole.PROCUREMENT_OFFICER.value,
        username="x@example.com",
    )
    assert _read_session(SECRET, cookie, TTL, now=iat + TTL + 1) is None


def test_v2_future_iat_rejected():
    uid = uuid.uuid4()
    cookie, _csrf, iat = _issue_session_v2(
        SECRET, user_id=uid, current_org_id=uuid.uuid4(),
        role=MembershipRole.PROCUREMENT_OFFICER.value,
        username="x@example.com",
    )
    assert _read_session(SECRET, cookie, TTL, now=iat - 10) is None


@pytest.mark.parametrize("missing", ["v", "user_id", "org_id", "role", "iat", "nonce", "legacy", "username"])
def test_v2_missing_claim_rejected(missing):
    now = int(time.time())
    base = {
        "v": 2,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": now,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
    }
    del base[missing]
    cookie = _make_custom_v2_cookie(base)
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_extra_unknown_claim_rejected():
    now = int(time.time())
    cookie = _make_custom_v2_cookie({
        "v": 2,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": now,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
        "extra_field": "should-not-parse",
    })
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_wrong_version_rejected():
    now = int(time.time())
    cookie = _make_custom_v2_cookie({
        "v": 3,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": now,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
    })
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_legacy_true_rejected():
    now = int(time.time())
    cookie = _make_custom_v2_cookie({
        "v": 2,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": now,
        "nonce": "x",
        "legacy": True,  # must be False — any True payload is not a V2 session
        "username": "x@example.com",
    })
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_bad_uuid_rejected():
    now = int(time.time())
    cookie = _make_custom_v2_cookie({
        "v": 2,
        "user_id": "not-a-uuid",
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": now,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
    })
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_bad_role_rejected():
    now = int(time.time())
    cookie = _make_custom_v2_cookie({
        "v": 2,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": "root",  # not in MembershipRole
        "iat": now,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
    })
    assert _read_session(SECRET, cookie, TTL, now=now + 1) is None


def test_v2_iat_as_bool_rejected():
    # Python bool is a subclass of int; must still be rejected.
    cookie = _make_custom_v2_cookie({
        "v": 2,
        "user_id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "iat": True,
        "nonce": "x",
        "legacy": False,
        "username": "x@example.com",
    })
    assert _read_session(SECRET, cookie, TTL) is None


def test_v2_non_json_payload_rejected():
    payload = b"\x02not-json-bytes"
    sig = _sign(SECRET, payload)
    cookie = f"{_b64url(payload)}.{_b64url(sig)}"
    assert _read_session(SECRET, cookie, TTL) is None


def test_v2_json_array_top_level_rejected():
    payload = b"\x02" + b"[1,2,3]"
    sig = _sign(SECRET, payload)
    cookie = f"{_b64url(payload)}.{_b64url(sig)}"
    assert _read_session(SECRET, cookie, TTL) is None


def test_v1_cannot_forge_legacy_false():
    # A V1 payload whose username literally contains the text
    # '"legacy":false' is still parsed by the V1 branch and yields
    # legacy_mode=True — the discriminator is the 0x02 prefix byte,
    # not the payload text. (Username cannot contain ':' in V1 since
    # V1 uses ':' as a field separator; use a ':'-free encoding.)
    cookie, _, iat = _issue_session(SECRET, 'alice "legacy" false')
    user = _read_session(SECRET, cookie, TTL, now=iat + 1)
    assert user is not None and user.legacy_mode is True
    assert user.username == 'alice "legacy" false'


# ---------- Dependency-level enforcement ----------------------------------


def test_require_session_rejects_v2_cookie():
    """Security correction: generic require_session MUST reject V2
    sessions so every business route stays V1-only until MVP-4."""
    cookie = _v2_cookie()
    req = _Req({SESSION_COOKIE: cookie})
    with pytest.raises(HTTPException) as exc:
        require_session(req, _Settings())  # type: ignore[arg-type]
    assert exc.value.status_code == 401
    assert exc.value.detail == "authentication_required"


def test_require_session_accepts_v1_cookie():
    cookie, _csrf, _iat = _issue_session(SECRET, "alice")
    req = _Req({SESSION_COOKIE: cookie})
    user = require_session(req, _Settings())  # type: ignore[arg-type]
    assert user.legacy_mode is True
    assert user.username == "alice"


def test_require_any_session_accepts_v2_cookie():
    cookie = _v2_cookie(username="buyer@example.com")
    req = _Req({SESSION_COOKIE: cookie})
    user = require_any_session(req, _Settings())  # type: ignore[arg-type]
    assert user.legacy_mode is False
    assert user.username == "buyer@example.com"


def test_require_any_session_accepts_v1_cookie():
    cookie, _csrf, _iat = _issue_session(SECRET, "alice")
    req = _Req({SESSION_COOKIE: cookie})
    user = require_any_session(req, _Settings())  # type: ignore[arg-type]
    assert user.legacy_mode is True


def test_both_dependencies_reject_missing_cookie():
    req = _Req({})
    for dep in (require_session, require_any_session):
        with pytest.raises(HTTPException) as exc:
            dep(req, _Settings())  # type: ignore[arg-type]
        assert exc.value.status_code == 401
        assert exc.value.detail == "authentication_required"


# ---------- V1 transition boundary ----------------------------------------


def test_require_legacy_v1_session_is_require_session_alias():
    """Lock the explicit V1-only name to the shared enforcement.

    ``require_legacy_v1_session`` is the preferred name for business
    routers that are deliberately staying on V1 during the Phase 3.6e
    migration. ``require_session`` is the backwards-compatible alias
    kept for in-flight imports. An accidental rebind that decoupled
    them would silently fork the V1 boundary; this assertion catches
    it.
    """
    assert require_legacy_v1_session is require_session


def test_require_legacy_v1_session_rejects_v2_cookie():
    """Same V1-only enforcement at the explicit name."""
    cookie = _v2_cookie()
    req = _Req({SESSION_COOKIE: cookie})
    with pytest.raises(HTTPException) as exc:
        require_legacy_v1_session(req, _Settings())  # type: ignore[arg-type]
    assert exc.value.status_code == 401
    assert exc.value.detail == "authentication_required"


def test_require_legacy_v1_session_accepts_v1_cookie():
    cookie, _csrf, _iat = _issue_session(SECRET, "alice")
    req = _Req({SESSION_COOKIE: cookie})
    user = require_legacy_v1_session(req, _Settings())  # type: ignore[arg-type]
    assert user.legacy_mode is True
