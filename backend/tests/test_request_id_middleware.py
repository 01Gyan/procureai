"""T31 Phase 3.6f-03 — request-id middleware.

Four behaviours proven against the real FastAPI app + one state-storage
check against a mini Starlette app that mounts the middleware alone.
No DB operations.

NOTE: deliberately no ``from __future__ import annotations`` — FastAPI's
dependency resolution reads function parameter annotations at import
time and PEP-563 string-ified annotations cannot be resolved inside a
local function scope (the Request type closure is empty), which would
turn ``request: Request`` into an unresolvable query parameter.
"""

import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.main import app
from app.middleware.request_id import (
    HEADER_NAME,
    REQUEST_ID_REGEX,
    request_id_middleware,
)


_HEX32 = re.compile(r"^[0-9a-f]{32}$")


def test_valid_incoming_id_is_echoed() -> None:
    with TestClient(app) as c:
        incoming = "req-abc_123-XYZ_456"  # 19 chars, within 8..64
        assert REQUEST_ID_REGEX.fullmatch(incoming)
        r = c.get("/health", headers={HEADER_NAME: incoming})
    assert r.status_code == 200
    assert r.headers[HEADER_NAME] == incoming


def test_missing_id_generates_uuid_and_echoes() -> None:
    with TestClient(app) as c:
        r = c.get("/health")
    assert r.status_code == 200
    rid = r.headers[HEADER_NAME]
    assert _HEX32.fullmatch(rid), rid
    assert REQUEST_ID_REGEX.fullmatch(rid)


def test_invalid_id_is_replaced() -> None:
    with TestClient(app) as c:
        # Each value fails the regex for a different reason.
        for bad in [
            "",                                       # empty
            "short",                                  # too short (5)
            "x" * 65,                                 # too long (65)
            "has spaces",                             # whitespace
            "has/slash",                              # forbidden char
            "has.dot",                                # dots not allowed
            "has\"quote",                             # quote
            "colon:value",                            # colon
            "angle<bracket>",                         # <>
        ]:
            r = c.get("/health", headers={HEADER_NAME: bad})
            assert r.status_code == 200
            rid = r.headers[HEADER_NAME]
            assert rid != bad, f"bad value leaked through: {bad!r}"
            assert _HEX32.fullmatch(rid), f"not a generated uuid for {bad!r}: {rid!r}"


def test_two_requests_without_header_get_distinct_ids() -> None:
    with TestClient(app) as c:
        a = c.get("/health").headers[HEADER_NAME]
        b = c.get("/health").headers[HEADER_NAME]
    assert a != b


def test_request_state_carries_request_id() -> None:
    """Downstream handlers must be able to read request.state.request_id."""
    from fastapi import Request

    mini = FastAPI()
    mini.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)

    @mini.get("/reflect")
    def _reflect(request: Request) -> dict:
        return {"state_id": request.state.request_id}

    with TestClient(mini) as c:
        incoming = "trace_0000000000000000"  # 22 chars, valid
        r = c.get("/reflect", headers={HEADER_NAME: incoming})
    assert r.status_code == 200, r.text
    assert r.json()["state_id"] == incoming
    assert r.headers[HEADER_NAME] == incoming
