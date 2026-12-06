"""HMAC-SHA256 bearer-token verifier for the MCP Streamable HTTP transport.

Implements the SDK 2.3.0 ``TokenVerifier`` protocol:
``async def verify_token(self, token: str) -> AccessToken | None``.

Token wire format::

    <base64url(payload_json)>.<base64url(hmac_sha256_signature)>

Where ``payload_json`` is a strict-schema JSON object with exactly these
keys: ``sub, iat, exp, scope, aud, org, role``. ``sub`` is the user id and
``org`` the organization id (both UUIDs); together with ``role`` they are
the identity the T31 gate re-checks against the DB on every tool call
(``app.mcp.tenant``). Tokens are minted only by ``mint_token`` behind an
authenticated T31 session (``POST /mcp/tokens``). Tokens without the
identity claims are rejected.

Every failure path returns ``None``. No exception escapes verify_token;
no secret, signature or raw token is ever placed in an error message.

shortcut: no per-token revocation list (it needs a table, i.e. a
migration). Revocation is by DB state — deactivating the user or
organization, removing the membership or changing its role revokes every
token on the next call — or by rotating MCP_HTTP_TOKEN_SECRET (revokes all).
Upgrade when single-token revocation is needed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Iterable
from uuid import UUID

from mcp.server.auth.provider import AccessToken

# Reuse existing base64url helpers; do not duplicate.
from app.auth import _b64url, _b64url_decode

_REQUIRED_KEYS = frozenset({"sub", "iat", "exp", "scope", "aud", "org", "role"})
_DEFAULT_CLOCK_SKEW_SECONDS = 60
_DEFAULT_MAX_TTL_SECONDS = 86_400  # 24h hard ceiling


class BearerTokenVerifier:
    """Verify HMAC-SHA256 bearer tokens.

    Construction values (secret, resource_url, required_scopes) are
    injected so tests can build a verifier without touching Settings.
    The HTTP entrypoint (T32 Step 4) will build the production instance
    from app.config.
    """

    def __init__(
        self,
        *,
        secret: str,
        resource_url: str,
        required_scopes: Iterable[str],
        clock_skew_seconds: int = _DEFAULT_CLOCK_SKEW_SECONDS,
        max_ttl_seconds: int = _DEFAULT_MAX_TTL_SECONDS,
    ) -> None:
        self._secret_bytes = secret.encode("utf-8")
        self._resource = resource_url.rstrip("/")
        self._required_scopes = set(required_scopes)
        self._clock_skew = clock_skew_seconds
        self._max_ttl = max_ttl_seconds

    def _sign(self, payload: bytes) -> bytes:
        return hmac.new(self._secret_bytes, payload, hashlib.sha256).digest()

    async def verify_token(self, token: str) -> AccessToken | None:
        data = self.decode(token)
        if data is None:
            return None
        return AccessToken(
            token=token,
            client_id=data["sub"],
            subject=data["sub"],
            scopes=list(data["scope"]),
            expires_at=data["exp"],
            resource=data["aud"],
        )

    def decode(self, token: Any) -> dict[str, Any] | None:
        """Verify signature + every claim; return the claims or None. Never raises."""
        try:
            return self._decode(token)
        except Exception:  # noqa: BLE001 — fail closed, never leak
            return None

    def _decode(self, token: Any) -> dict[str, Any] | None:
        # Shape
        if not isinstance(token, str) or not token or "." not in token:
            return None
        try:
            payload_b64, sig_b64 = token.split(".", 1)
            payload_bytes = _b64url_decode(payload_b64)
            got_sig = _b64url_decode(sig_b64)
        except (ValueError, TypeError):
            return None

        # Signature (constant-time)
        if not hmac.compare_digest(self._sign(payload_bytes), got_sig):
            return None

        # JSON object with EXACTLY the required keys
        try:
            data = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(data, dict) or set(data.keys()) != _REQUIRED_KEYS:
            return None

        sub, iat, exp = data["sub"], data["iat"], data["exp"]
        scope, aud = data["scope"], data["aud"]

        # Claim types (bool is a subclass of int — reject it for iat/exp)
        if not isinstance(sub, str) or not sub or not _is_uuid(sub):
            return None
        if not isinstance(data["org"], str) or not _is_uuid(data["org"]):
            return None
        if not isinstance(data["role"], str) or not data["role"]:
            return None
        if not isinstance(iat, int) or isinstance(iat, bool):
            return None
        if not isinstance(exp, int) or isinstance(exp, bool):
            return None
        if not isinstance(scope, list) or not all(isinstance(s, str) for s in scope):
            return None
        if not isinstance(aud, str) or not aud:
            return None

        # Temporal checks
        now = int(time.time())
        if exp <= iat:
            return None
        if (exp - iat) > self._max_ttl:
            return None
        if iat > now + self._clock_skew:
            return None
        if exp <= now:
            return None

        # Scopes: every required scope must be present
        if not self._required_scopes.issubset(scope):
            return None

        # Resource / audience (trailing-slash tolerant string compare)
        if aud.rstrip("/") != self._resource:
            return None

        return data


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def mint_token(
    *,
    secret: str,
    user_id: UUID,
    organization_id: UUID,
    role: str,
    scopes: Iterable[str],
    audience: str,
    ttl_seconds: int,
) -> tuple[str, int]:
    """Sign a token for an identity the caller has ALREADY authorised via the
    T31 gate. Returns ``(token, exp)``. Lifetime is clamped to the verifier's
    24 h ceiling."""
    if not secret or ttl_seconds <= 0:
        raise ValueError("token signing is not configured")
    now = int(time.time())
    payload = {
        "sub": str(user_id), "iat": now, "exp": now + min(ttl_seconds, _DEFAULT_MAX_TTL_SECONDS),
        "scope": list(scopes), "aud": audience.rstrip("/"),
        "org": str(organization_id), "role": role,
    }
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return f"{_b64url(body)}.{_b64url(sig)}", payload["exp"]


__all__ = ["BearerTokenVerifier", "mint_token"]
