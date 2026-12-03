"""MCP Streamable HTTP entrypoint (T32 Step 4).

Boot-time guards before ``server.run()``:

* ``MCP_HTTP_ENABLED`` must be true.
* ``MCP_HTTP_TOKEN_SECRET`` must be non-empty and at least 32 characters.
* ``MCP_HTTP_ISSUER_URL`` and ``MCP_HTTP_RESOURCE_URL`` must be non-empty
  (``AuthSettings`` requires both URLs).
* ``MCP_HTTP_HOST`` must be a loopback address — ``127.0.0.1``,
  ``localhost`` or ``::1``. Any other host is refused; external exposure
  is operator-choice behind a reverse proxy.

Never logs the secret, bearer token, or signature. The verifier itself
never surfaces these in error paths (see ``app.mcp.auth``).

Run it with:  ``python -m app.mcp.http``
"""

from __future__ import annotations

import logging

from app.config import Settings, get_settings
from app.mcp.server import build_server

logger = logging.getLogger(__name__)

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MIN_SECRET_LEN = 32


def _validate(settings: Settings) -> None:
    """Raise RuntimeError on any misconfiguration. Never includes the
    secret value in the message."""
    if not settings.mcp_http_enabled:
        raise RuntimeError(
            "MCP HTTP transport is disabled. "
            "Set MCP_HTTP_ENABLED=true to start it."
        )
    if not settings.mcp_http_token_secret:
        raise RuntimeError(
            "MCP_HTTP_TOKEN_SECRET is empty. "
            f"Set a secret of at least {_MIN_SECRET_LEN} characters."
        )
    if len(settings.mcp_http_token_secret) < _MIN_SECRET_LEN:
        raise RuntimeError(
            f"MCP_HTTP_TOKEN_SECRET must be at least {_MIN_SECRET_LEN} characters."
        )
    if not settings.mcp_http_issuer_url:
        raise RuntimeError(
            "MCP_HTTP_ISSUER_URL is empty. "
            "Set it (reusing MCP_HTTP_RESOURCE_URL is acceptable for a resource-only deploy)."
        )
    if not settings.mcp_http_resource_url:
        raise RuntimeError(
            "MCP_HTTP_RESOURCE_URL is empty. "
            "Set it to the externally-reachable base URL of this MCP server."
        )
    if settings.mcp_http_host not in _ALLOWED_HOSTS:
        raise RuntimeError(
            f"MCP_HTTP_HOST={settings.mcp_http_host!r} is not a loopback address. "
            "Only 127.0.0.1, localhost or ::1 are allowed. "
            "Front with a reverse proxy for external exposure."
        )


def main() -> None:
    settings = get_settings()
    _validate(settings)
    server = build_server(with_http_auth=True)
    logger.info(
        "Starting MCP Streamable HTTP on %s:%d/mcp (required_scopes=%s)",
        settings.mcp_http_host,
        settings.mcp_http_port,
        settings.mcp_http_required_scopes,
    )
    server.run(
        transport="streamable-http",
        host=settings.mcp_http_host,
        port=settings.mcp_http_port,
        streamable_http_path="/mcp",
    )


if __name__ == "__main__":
    main()
