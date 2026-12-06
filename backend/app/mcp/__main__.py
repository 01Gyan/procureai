"""Entry point: run the ProcureAI MCP server over stdio.

Usage (from backend/):

    .venv\\Scripts\\python.exe -m app.mcp

Every tool call requires a ProcureAI-issued token (``POST /mcp/tokens``)
in the ``PROCUREAI_MCP_TOKEN`` environment variable of this process —
set it in the MCP client's server configuration, never in ``backend/.env``.
It is verified and re-authorised with the same rules as the HTTP transport
(``app.mcp.tenant``); without it every tool returns ``unauthorized``.
"""

from __future__ import annotations

from app.mcp.server import build_server


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
