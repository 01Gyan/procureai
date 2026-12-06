"""T32 Step 4 — Streamable HTTP entrypoint tests.

No DB, no network, no Docker. Covers:
  * boot-time guards (_validate)
  * build_server(with_http_auth=True) wiring (verifier + AuthSettings)
  * Starlette route wrapped in RequireAuthMiddleware
  * Global AuthenticationMiddleware wires BearerAuthBackend
  * verifier rejects a fabricated invalid token
  * stdio build unchanged + 5-tool parity between both builds
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from app.mcp import http as http_mod
from app.mcp.auth import BearerTokenVerifier
from app.mcp.server import build_server

# `app.mcp.__init__` re-exports the MCPServer *instance* as `server`, which
# shadows the submodule when accessed via attribute lookup. Use sys.modules
# so monkeypatch targets the real module namespace (same trick as
# test_mcp_contract.py).
_srv_mod = sys.modules["app.mcp.server"]

_VALID_SECRET = "a-32-byte-secret-for-tests-ok-1234567"  # 37 chars (>=32)
_RESOURCE = "http://127.0.0.1:8001"


def _settings(**overrides):
    base = dict(
        mcp_http_enabled=True,
        mcp_http_host="127.0.0.1",
        mcp_http_port=8001,
        mcp_http_token_secret=_VALID_SECRET,
        mcp_http_token_ttl_seconds=3600,
        mcp_http_required_scopes="procureai.read",
        mcp_http_issuer_url=_RESOURCE,
        mcp_http_resource_url=_RESOURCE,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


# ---- 1. Boot-time guards ----------------------------------------------------


def test_validate_refuses_when_disabled():
    with pytest.raises(RuntimeError, match="disabled"):
        http_mod._validate(_settings(mcp_http_enabled=False))


def test_validate_refuses_empty_secret():
    with pytest.raises(RuntimeError, match="empty"):
        http_mod._validate(_settings(mcp_http_token_secret=""))


@pytest.mark.parametrize("short", ["x", "short", "a" * 31])
def test_validate_refuses_short_secret(short):
    with pytest.raises(RuntimeError, match="at least 32"):
        http_mod._validate(_settings(mcp_http_token_secret=short))


def test_validate_accepts_exact_32_char_secret():
    # Boundary: exactly 32 chars must pass.
    http_mod._validate(_settings(mcp_http_token_secret="a" * 32))


def test_validate_refuses_empty_issuer_url():
    with pytest.raises(RuntimeError, match="MCP_HTTP_ISSUER_URL"):
        http_mod._validate(_settings(mcp_http_issuer_url=""))


def test_validate_refuses_empty_resource_url():
    with pytest.raises(RuntimeError, match="MCP_HTTP_RESOURCE_URL"):
        http_mod._validate(_settings(mcp_http_resource_url=""))


@pytest.mark.parametrize(
    "bad_host", ["0.0.0.0", "10.0.0.5", "example.com", "192.168.1.1", "", "::"]
)
def test_validate_refuses_non_loopback_host(bad_host):
    with pytest.raises(RuntimeError, match="loopback"):
        http_mod._validate(_settings(mcp_http_host=bad_host))


@pytest.mark.parametrize("good_host", ["127.0.0.1", "localhost", "::1"])
def test_validate_accepts_loopback_hosts(good_host):
    http_mod._validate(_settings(mcp_http_host=good_host))  # no raise


def test_validate_error_messages_do_not_contain_secret():
    # Belt-and-braces: a weak-secret error must never echo the secret.
    secret = "weak-but-identifiable-sentinel-xx"
    try:
        http_mod._validate(_settings(mcp_http_token_secret=secret))
    except RuntimeError as exc:
        assert secret not in str(exc)


# ---- 2. build_server(with_http_auth=True) wiring ---------------------------


def test_stdio_build_has_no_token_verifier():
    srv = build_server()
    assert srv._token_verifier is None
    assert srv.settings.auth is None


def test_http_build_wires_verifier_and_auth_settings(monkeypatch):
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())
    srv = build_server(with_http_auth=True)

    assert isinstance(srv._token_verifier, BearerTokenVerifier)
    auth = srv.settings.auth
    assert auth is not None
    assert auth.validate_token_resource is True
    assert str(auth.resource_server_url).rstrip("/") == _RESOURCE
    assert "procureai.read" in (auth.required_scopes or [])


def test_http_build_scope_parsing_handles_comma_and_whitespace(monkeypatch):
    monkeypatch.setattr(
        _srv_mod, "get_settings",
        lambda: _settings(mcp_http_required_scopes="a, b ,c"),
    )
    srv = build_server(with_http_auth=True)
    assert set(srv.settings.auth.required_scopes) == {"a", "b", "c"}


# ---- 3. Eleven-tool parity ---------------------------------------------------


# Five original tools + six T20–T29 specialists (all tenant-gated per call).
_SLICE5_NAMES = {
    "riskgraph.get", "decisions.scores", "compliance.checks.list",
    "bidlevel.get", "anomaly.flags.list",
    "leadtime.predict", "schedule.risk.assess", "speccheck.semantic.evaluate",
    "matching.rerank", "alternatives.find", "supplier.prequalify",
}


def test_both_transports_expose_identical_eleven_tools(monkeypatch):
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())
    stdio = asyncio.run(build_server().list_tools())
    http = asyncio.run(build_server(with_http_auth=True).list_tools())
    shape = lambda ts: {t.name: (t.description, t.input_schema) for t in ts}
    assert {t.name for t in stdio} == _SLICE5_NAMES
    assert {t.name for t in http} == _SLICE5_NAMES
    assert shape(stdio) == shape(http)


# ---- 4. Starlette structural checks (no live HTTP) --------------------------


def test_mcp_route_wrapped_in_require_auth_middleware(monkeypatch):
    from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())
    srv = build_server(with_http_auth=True)
    app = srv.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")

    mcp_route = next(
        r for r in app.routes if getattr(r, "path", None) == "/mcp"
    )
    assert isinstance(mcp_route.endpoint, RequireAuthMiddleware)
    assert "procureai.read" in mcp_route.endpoint.required_scopes


def test_global_middleware_wires_bearer_backend(monkeypatch):
    from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend
    from starlette.middleware.authentication import AuthenticationMiddleware
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())
    srv = build_server(with_http_auth=True)
    app = srv.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")

    auth_mw = next(
        m for m in app.user_middleware if m.cls is AuthenticationMiddleware
    )
    backend = auth_mw.kwargs.get("backend")
    assert isinstance(backend, BearerAuthBackend)
    assert isinstance(backend.token_verifier, BearerTokenVerifier)
    # resource_server_url is propagated (validate_token_resource=True → not None)
    assert backend.resource_server_url is not None


# ---- 5. Verifier integration -----------------------------------------------


def test_verifier_rejects_fabricated_invalid_token(monkeypatch):
    monkeypatch.setattr(_srv_mod, "get_settings", lambda: _settings())
    srv = build_server(with_http_auth=True)
    verifier = srv._token_verifier
    assert asyncio.run(verifier.verify_token("not-a-valid-bearer-token")) is None
    assert asyncio.run(verifier.verify_token("")) is None
    assert asyncio.run(verifier.verify_token("AAAA.BBBB")) is None


# ---- 6. Stdio preservation -------------------------------------------------


def test_stdio_entrypoint_main_still_callable():
    from app.mcp.__main__ import main as stdio_main
    assert callable(stdio_main)


def test_stdio_build_lists_all_eleven_tools():
    names = {t.name for t in asyncio.run(build_server().list_tools())}
    assert names == _SLICE5_NAMES


# ---- 7. Default-host policy is loopback ------------------------------------


def test_default_settings_bind_is_loopback():
    s = _settings()
    assert s.mcp_http_host in {"127.0.0.1", "localhost", "::1"}
