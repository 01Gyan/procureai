"""Unit tests for BearerTokenVerifier (T32 Step 3).

No DB, no network, no Docker. All tokens are signed by a test-only
helper inside this module; no production token issuer exists.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any

import pytest

from app.mcp.auth import BearerTokenVerifier

_SECRET = "test-secret-32-bytes-for-mcp-auth--" * 1  # ≥32 chars, test-only
_OTHER_SECRET = "another-test-secret-32-bytes-mcp----"
_RESOURCE = "http://127.0.0.1:8001"
_REQUIRED = ["procureai.read"]


# ---- test-only signer -------------------------------------------------------


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _sign(payload_bytes: bytes, secret: str = _SECRET) -> bytes:
    return hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).digest()


def _make_token(
    payload: Any,
    *,
    secret: str = _SECRET,
    payload_override_bytes: bytes | None = None,
) -> str:
    """Sign and encode a token. When `payload_override_bytes` is passed, it
    is signed and encoded verbatim (used to craft non-JSON / non-dict bodies
    that still carry a valid signature)."""
    if payload_override_bytes is not None:
        payload_bytes = payload_override_bytes
    else:
        payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = _sign(payload_bytes, secret)
    return f"{_b64url(payload_bytes)}.{_b64url(sig)}"


_SUB = "11111111-1111-4111-8111-111111111111"   # user id claim
_ORG = "22222222-2222-4222-8222-222222222222"   # organization id claim


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base = {
        "sub": _SUB,
        "iat": now - 1,
        "exp": now + 600,
        "scope": ["procureai.read"],
        "aud": _RESOURCE,
        "org": _ORG,
        "role": "procurement_officer",
    }
    base.update(overrides)
    return base


@pytest.fixture
def verifier() -> BearerTokenVerifier:
    return BearerTokenVerifier(
        secret=_SECRET,
        resource_url=_RESOURCE,
        required_scopes=_REQUIRED,
    )


def _verify(v: BearerTokenVerifier, token: str):
    return asyncio.run(v.verify_token(token))


# ---- 1. Valid token --------------------------------------------------------


def test_valid_token_returns_populated_access_token(verifier):
    payload = _valid_payload()
    token = _make_token(payload)
    access = _verify(verifier, token)
    assert access is not None
    assert access.token == token
    assert access.client_id == _SUB
    assert access.subject == _SUB
    assert access.scopes == ["procureai.read"]
    assert access.expires_at == payload["exp"]
    assert access.resource == _RESOURCE


def test_signer_roundtrip(verifier):
    # #22: test-only signer round-trip succeeds. Explicit guard the helper
    # itself produces verifier-acceptable tokens.
    token = _make_token(_valid_payload())
    assert _verify(verifier, token) is not None


# ---- 2-6. Shape / signature / secret ---------------------------------------


@pytest.mark.parametrize("token", ["", "no-dot-separator", ".", "   "])
def test_malformed_shape_rejected(verifier, token):
    assert _verify(verifier, token) is None


def test_tampered_payload_rejected(verifier):
    token = _make_token(_valid_payload())
    head, dot, tail = token.partition(".")
    # Flip one byte in the payload segment (preserve length so split still works).
    flipped = ("A" if head[0] != "A" else "B") + head[1:]
    assert _verify(verifier, flipped + dot + tail) is None


def test_tampered_signature_rejected(verifier):
    token = _make_token(_valid_payload())
    head, dot, tail = token.partition(".")
    flipped = ("A" if tail[0] != "A" else "B") + tail[1:]
    assert _verify(verifier, head + dot + flipped) is None


def test_wrong_secret_rejected(verifier):
    token = _make_token(_valid_payload(), secret=_OTHER_SECRET)
    assert _verify(verifier, token) is None


# ---- 7-10. Temporal --------------------------------------------------------


def test_expired_token_rejected(verifier):
    now = int(time.time())
    token = _make_token(_valid_payload(iat=now - 200, exp=now - 10))
    assert _verify(verifier, token) is None


def test_iat_too_far_in_future_rejected(verifier):
    now = int(time.time())
    # clock skew default is 60s — 120s in the future must be rejected
    token = _make_token(_valid_payload(iat=now + 120, exp=now + 720))
    assert _verify(verifier, token) is None


def test_exp_equal_or_before_iat_rejected(verifier):
    now = int(time.time())
    token_eq = _make_token(_valid_payload(iat=now, exp=now))
    token_before = _make_token(_valid_payload(iat=now, exp=now - 1))
    assert _verify(verifier, token_eq) is None
    assert _verify(verifier, token_before) is None


def test_lifetime_over_24h_rejected(verifier):
    now = int(time.time())
    token = _make_token(_valid_payload(iat=now, exp=now + 86_401))
    assert _verify(verifier, token) is None


def test_lifetime_at_24h_accepted(verifier):
    now = int(time.time())
    token = _make_token(_valid_payload(iat=now - 1, exp=now - 1 + 86_400))
    assert _verify(verifier, token) is not None


# ---- 11-13. Encoding / JSON shape ------------------------------------------


def test_malformed_base64_rejected(verifier):
    # Signature segment contains disallowed characters for urlsafe b64.
    assert _verify(verifier, "AAAA.***not-base64***") is None


def test_non_json_payload_rejected(verifier):
    token = _make_token(None, payload_override_bytes=b"not-json-at-all")
    assert _verify(verifier, token) is None


def test_json_array_payload_rejected(verifier):
    token = _make_token([1, 2, 3])
    assert _verify(verifier, token) is None


# ---- 14. Missing / extra required claims -----------------------------------


@pytest.mark.parametrize("drop_key", ["sub", "iat", "exp", "scope", "aud", "org", "role"])
def test_missing_required_claim_rejected(verifier, drop_key):
    payload = _valid_payload()
    payload.pop(drop_key)
    assert _verify(verifier, _make_token(payload)) is None


def test_unknown_top_level_claim_rejected(verifier):
    payload = _valid_payload()
    payload["iss"] = "someone"
    assert _verify(verifier, _make_token(payload)) is None


# ---- 15-18. Type / scope / resource ----------------------------------------


@pytest.mark.parametrize("bad_scope", ["procureai.read", [1, 2], [None], [True]])
def test_invalid_scope_type_rejected(verifier, bad_scope):
    assert _verify(verifier, _make_token(_valid_payload(scope=bad_scope))) is None


def test_missing_required_scope_rejected(verifier):
    assert _verify(verifier, _make_token(_valid_payload(scope=["other.scope"]))) is None


def test_scope_superset_accepted(verifier):
    token = _make_token(_valid_payload(scope=["procureai.read", "procureai.admin"]))
    access = _verify(verifier, token)
    assert access is not None
    assert "procureai.read" in access.scopes
    assert "procureai.admin" in access.scopes


def test_wrong_resource_rejected(verifier):
    token = _make_token(_valid_payload(aud="http://attacker.example/mcp"))
    assert _verify(verifier, token) is None


def test_trailing_slash_only_resource_difference_accepted(verifier):
    token = _make_token(_valid_payload(aud=_RESOURCE + "/"))
    access = _verify(verifier, token)
    assert access is not None
    assert access.resource == _RESOURCE + "/"


def test_non_string_sub_rejected(verifier):
    for bad in (None, 123, True, [], "", "amber"):  # sub must be a user UUID
        assert _verify(verifier, _make_token(_valid_payload(sub=bad))) is None


def test_invalid_identity_claims_rejected(verifier):
    for bad in (None, 123, "", "not-a-uuid"):
        assert _verify(verifier, _make_token(_valid_payload(org=bad))) is None
    for bad in (None, 123, ""):
        assert _verify(verifier, _make_token(_valid_payload(role=bad))) is None


def test_bool_iat_rejected(verifier):
    # bool is a subclass of int; must still be rejected.
    assert _verify(verifier, _make_token(_valid_payload(iat=True))) is None


# ---- 20-21. No secret / token leakage --------------------------------------


_FAILURE_TOKENS = [
    "",                                         # empty
    "no-dot",                                   # missing separator
    "AAAA.***",                                 # malformed b64
    # tampered signature on an otherwise-valid token; computed inside the test
]


def test_failure_paths_never_raise_or_leak(verifier):
    # Build a batch of failure-inducing tokens and assert none raise and none
    # of the verifier's internal state leaks via the exception path.
    valid = _make_token(_valid_payload())
    head, dot, tail = valid.partition(".")
    tampered = head + dot + ("A" if tail[0] != "A" else "B") + tail[1:]
    wrong_secret = _make_token(_valid_payload(), secret=_OTHER_SECRET)

    cases = [
        "", "no-dot", "AAAA.***",
        tampered, wrong_secret,
        _make_token({"not": "a required schema"}),
    ]
    for t in cases:
        assert _verify(verifier, t) is None  # no exception, no truthy result


def test_returned_access_token_does_not_expose_secret(verifier):
    access = _verify(verifier, _make_token(_valid_payload()))
    assert access is not None
    dump = access.model_dump()
    rendered = json.dumps(dump, default=str) + " " + repr(access)
    # The HMAC secret must never appear anywhere in the returned object.
    assert _SECRET not in rendered
    # Also: the verifier does not round-trip the HMAC signature into the
    # AccessToken as a separate field. (Token itself contains the sig by
    # design; that is the bearer value the SDK already stores.)
