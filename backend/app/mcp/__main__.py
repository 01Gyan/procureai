"""Entry point: run the ProcureAI MCP server over stdio.

Usage (from backend/):

    .venv\\Scripts\\python.exe -m app.mcp

Streamable HTTP transport is wired in the SDK but intentionally not exposed
from this entry point for the hackathon — stdio is enough for a local MCP
Inspector / Amber client. Any shift to HTTP must land with authN first.
"""

from __future__ import annotations

from app.mcp.server import build_server


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
