"""T32 Step 5 — HTTP transport + security tests.

ASGI-level verification of the authenticated Streamable HTTP transport.
No real server is started: ``httpx.ASGITransport`` drives the Starlette
app in-process. No DB, no network, no Docker.

Tests use ``stateless_http=True`` and disable DNS-rebinding protection so
each request is self-contained and the ``127.0.0.1`` test base_url works
through the transport-security layer. Production behaviour (loopback-only
bind + DNS rebinding auto-enabled) is enforced by ``_validate`` and is
exercised in ``tests/test_mcp_http_entrypoint.py``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sys
import time
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mcp.server.transport_security import TransportSecuritySettings

from app.mcp.auth import BearerTokenVerifier
from app.mcp.server import build_server

# Attribute shadowing: app.mcp.__init__ re-exports `server` (the MCPServer
# instance). Reach the module via sys.modules for monkeypatch targets.
_srv_mod = sys.modules["app.mcp.server"]

_SECRET = "a-32-byte-secret-for-http-tests-abcd"  # 36 chars
_RESOURCE = "http://127.0.0.1:8001"
_REQUIRED_CSV = "procureai.read"
_REQUIRED_LIST = ["procureai.read"]

_MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


# ---- fixtures + helpers -----------------------------------------------------


def _settings(**overrides: Any) -> SimpleNamespace:
    base = dict(
        mcp_http_enabled=True,
        mcp_http_host="127.0.0.1",
        mcp_http_port=8001,
        mcp_http_token_secret=_SECRET,
        mcp_http_token_ttl_seconds=3600,
        mcp_http_required_scopes=_REQUIRED_CSV,
        mcp_http_issuer_url=_RESOURCE,
        mcp_http_resource_url=_RESOURCE,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _sign_token(payload: dict[str, Any], *, secret: str = _SECRET) -> str:
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).digest()
    return f"{_b64url(payload_bytes)}.{_b64url(sig)}"


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base: dict[str, Any] = {
        "sub": "amber",
        "iat": now - 1,
        "exp": now + 600,
        "scope": list(_REQUIRED_LIST),
        "aud": _RESOURCE,
    }
    base.update(overrides)
    return base


def _build_asgi(*, server, stateless_http: bool = True):
    return server.streamable_http_app(
        streamable_http_path="/mcp",
        host="127.0.0.1",
        stateless_http=stateless_http,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
        ),
    )


async def _apost(
    asgi_app,
    *,
    token: str | None = None,
    body: dict | list | None = None,
    extra_headers: dict[str, str] | None = None,
) -> httpx.Response:
    headers = dict(_MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    if body is None:
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/list",
            "params": {},
        }
    transport = httpx.ASGITransport(app=asgi_app)
    # SDK's StreamableHTTPSessionManager spins up its task group inside the
    # Starlette lifespan; without entering lifespan the manager raises
    # "Task group is not initialized". Short-circuited 401/403 responses
    # from the bearer middleware never reach the manager, but a valid token
    # does — so we enter lifespan for every request to keep tests symmetric.
    async with asgi_app.router.lifespan_context(asgi_app):
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8001",
        ) as c:
            return await c.post("/mcp", json=body, headers=headers)


def _post(
    asgi_app,
    *,
    token: str | None = None,
    body: dict | list | None = None,
    extra_headers: dict[str, str] | None = None,
) -> httpx.Response:
    return asyncio.run(_apost(
        asgi_app, token=token, body=body, extra_headers=extra_headers,
    ))


@pytest.fixture
def patch_settings(monkeypatch):
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())


@pytest.fixture
def asgi_app(patch_settings):
    srv = build_server(with_http_auth=True)
    return _build_asgi(server=srv)


# ---- 1-2. Missing / invalid / tampered / expired token → 401 ---------------


def test_missing_bearer_token_returns_401(asgi_app):
    r = _post(asgi_app)
    assert r.status_code == 401
    assert any(k.lower() == "www-authenticate" for k in r.headers.keys())


def test_invalid_bearer_token_returns_401(asgi_app):
    r = _post(asgi_app, token="not-a-valid-token")
    assert r.status_code == 401


def test_tampered_token_returns_401(asgi_app):
    valid = _sign_token(_valid_payload())
    head, _, tail = valid.partition(".")
    tampered = head + "." + ("A" if tail[0] != "A" else "B") + tail[1:]
    r = _post(asgi_app, token=tampered)
    assert r.status_code == 401


def test_expired_token_returns_401(asgi_app):
    now = int(time.time())
    expired = _sign_token(_valid_payload(iat=now - 7200, exp=now - 3600))
    r = _post(asgi_app, token=expired)
    assert r.status_code == 401


# ---- 3. Wrong scope → 403 ---------------------------------------------------
# Belt-and-braces note: our production verifier rejects tokens missing the
# required scope with None → 401. To exercise the SDK's RequireAuthMiddleware
# 403 path, we replace the server's verifier with a permissive one that
# accepts any valid-signature token (ignoring scope). This proves the SDK's
# secondary scope enforcement still fires; nothing in the production path
# changes.


def test_wrong_scope_returns_403(patch_settings):
    srv = build_server(with_http_auth=True)
    srv._token_verifier = BearerTokenVerifier(
        secret=_SECRET, resource_url=_RESOURCE, required_scopes=[],
    )
    app = _build_asgi(server=srv)
    token = _sign_token(_valid_payload(scope=["other.scope"]))
    r = _post(app, token=token)
    assert r.status_code == 403
    body = r.json()
    assert body.get("error") == "insufficient_scope"


# ---- 4. Wrong resource/audience → 401 --------------------------------------


def test_wrong_resource_audience_returns_401(asgi_app):
    token = _sign_token(_valid_payload(aud="http://attacker.example/mcp"))
    r = _post(asgi_app, token=token)
    assert r.status_code == 401


# ---- 5. Valid token → auth layer passes; MCP response reached --------------


def test_valid_token_passes_auth_layer_and_reaches_mcp(asgi_app):
    """A valid token must get past the auth middleware. We don't assert on
    the MCP framing (which may require a full initialize handshake) — only
    that the response is NOT an auth failure (401/403)."""
    token = _sign_token(_valid_payload())
    r = _post(asgi_app, token=token)
    assert r.status_code != 401
    assert r.status_code != 403
    # The response should not carry an OAuth-style auth error either.
    try:
        body = r.json()
    except Exception:
        body = {}
    if isinstance(body, dict):
        assert body.get("error") not in {"invalid_token", "insufficient_scope"}


def test_valid_token_with_scope_superset_accepted(asgi_app):
    token = _sign_token(_valid_payload(scope=["procureai.read", "procureai.admin"]))
    r = _post(asgi_app, token=token)
    assert r.status_code not in (401, 403)


def test_trailing_slash_only_audience_accepted(asgi_app):
    token = _sign_token(_valid_payload(aud=_RESOURCE + "/"))
    r = _post(asgi_app, token=token)
    assert r.status_code not in (401, 403)


def test_production_verifier_rejects_missing_required_scope_with_401(asgi_app):
    """Belt-and-braces production path: a correctly signed token whose
    `scope` claim lacks the required scope is rejected by our verifier
    before the SDK's RequireAuthMiddleware runs, yielding 401 (not 403).
    The 403 path is covered above with a permissive verifier override."""
    token = _sign_token(_valid_payload(scope=["other.scope"]))
    r = _post(asgi_app, token=token)
    assert r.status_code == 401


# ---- 6. HTTP / stdio parity -------------------------------------------------


_SLICE5_NAMES = {
    "riskgraph.get", "decisions.scores", "compliance.checks.list",
    "bidlevel.get", "anomaly.flags.list",
}


def test_http_and_stdio_expose_identical_tool_names_and_schemas(patch_settings):
    stdio = asyncio.run(build_server().list_tools())
    http = asyncio.run(build_server(with_http_auth=True).list_tools())
    shape = lambda ts: {t.name: (t.description, t.input_schema) for t in ts}
    assert {t.name for t in stdio} == _SLICE5_NAMES
    assert {t.name for t in http} == _SLICE5_NAMES
    assert shape(stdio) == shape(http)


# ---- 7. Authenticated tool call reaches the wrapper (safe stub) ------------


class _NoopSessionCM:
    """SessionLocal() stand-in: the stubbed impl does not touch the DB."""

    def __enter__(self): return None
    def __exit__(self, *_a): return False


def test_initialize_handshake_then_tool_call_invokes_stub(patch_settings, monkeypatch):
    """Full MCP wire exchange over Streamable HTTP in stateful mode with
    JSON responses (no SSE parsing):

      1. POST initialize  → captures ``mcp-session-id`` header.
      2. POST notifications/initialized (session id attached).
      3. POST tools/call  → invokes the stubbed ``riskgraph_impl``.

    Monkeypatches `SessionLocal` to a no-op context manager and
    `riskgraph_impl` to a recording stub — DB is not touched.
    """
    calls: list[dict[str, Any]] = []

    def _stub_riskgraph_impl(db, project_id):
        # Same signature as production. `db` is None (noop CM).
        calls.append({"project_id": str(project_id)})
        return {
            "specialist": "riskgraph",
            "specialist_version": "0.1",
            "envelope_version": "1.0",
            "status": "ok",
            "payload": {"project_id": str(project_id), "suppliers": []},
        }

    monkeypatch.setattr(_srv_mod, "SessionLocal", lambda: _NoopSessionCM())
    monkeypatch.setattr(_srv_mod, "riskgraph_impl", _stub_riskgraph_impl)

    srv = build_server(with_http_auth=True)
    app = srv.streamable_http_app(
        streamable_http_path="/mcp",
        host="127.0.0.1",
        stateless_http=False,       # stateful: issues mcp-session-id
        json_response=True,         # plain JSON, avoids SSE parsing
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
        ),
    )
    token = _sign_token(_valid_payload())
    auth_headers = {**_MCP_HEADERS, "Authorization": f"Bearer {token}"}

    async def _flow():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8001",
            ) as c:
                init_body = {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "t32-step5-test", "version": "0"},
                    },
                }
                r_init = await c.post("/mcp", json=init_body, headers=auth_headers)
                assert r_init.status_code == 200, (r_init.status_code, r_init.text)
                session_id = r_init.headers.get("mcp-session-id")
                assert session_id, f"no mcp-session-id in headers: {dict(r_init.headers)}"
                sid_headers = {**auth_headers, "mcp-session-id": session_id}

                initd_body = {
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized",
                    "params": {},
                }
                r_initd = await c.post("/mcp", json=initd_body, headers=sid_headers)
                assert r_initd.status_code in (200, 202), (r_initd.status_code, r_initd.text)

                call_body = {
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "riskgraph.get",
                        "arguments": {
                            "project_id": "00000000-0000-0000-0000-000000000000",
                        },
                    },
                }
                r_call = await c.post("/mcp", json=call_body, headers=sid_headers)
                return r_call

    r = asyncio.run(_flow())
    assert r.status_code == 200, (r.status_code, r.text)
    # Mock invoked exactly once with the forwarded project_id.
    assert len(calls) == 1, f"stub not invoked; response={r.text!r}"
    assert calls[0]["project_id"] == "00000000-0000-0000-0000-000000000000"
    # JSON-RPC response envelope carries the result from our stub.
    body = r.json()
    assert body.get("id") == 2
    assert "result" in body, body


# ---- 8. Session lifecycle ---------------------------------------------------


def test_stateless_mode_handles_single_request_without_session_id(asgi_app):
    """Stateless mode must accept a request with no mcp-session-id header
    (auth must still pass for a valid token, no 401/403)."""
    token = _sign_token(_valid_payload())
    r = _post(asgi_app, token=token)
    assert r.status_code not in (401, 403)


def test_stateful_mode_still_enforces_auth(patch_settings):
    """In stateful mode (default) a missing session id usually triggers an
    MCP-level error — but auth must still fire first: no bearer → 401."""
    srv = build_server(with_http_auth=True)
    app = _build_asgi(server=srv, stateless_http=False)
    r = _post(app)  # no token
    assert r.status_code == 401


# ---- 9. Stdio transport unchanged ------------------------------------------


def test_stdio_entrypoint_main_still_callable():
    from app.mcp.__main__ import main as stdio_main
    assert callable(stdio_main)


def test_stdio_build_lists_the_five_tools():
    names = {t.name for t in asyncio.run(build_server().list_tools())}
    assert names == _SLICE5_NAMES
