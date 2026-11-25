"""MCP server exposing ProcureAI specialists as Kaya-callable tools.

The server lives in :mod:`app.mcp.server` and is runnable via
``python -m app.mcp`` (stdio transport).
"""

from app.mcp.server import SPECIALIST_VERSION, server

__all__ = ["SPECIALIST_VERSION", "server"]
