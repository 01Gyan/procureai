"""Request-ID middleware (T31 Phase 3.6f-03).

Assigns every request a stable identifier for audit attribution and
log correlation.

* An incoming ``X-Request-ID`` header is accepted only when it matches
  ``REQUEST_ID_REGEX`` — ASCII-alphanumeric plus ``_`` and ``-``, 8 to
  64 characters. A malformed value is silently replaced with a freshly
  generated one; the middleware never returns an error to the caller
  for a bad header (fail-open on input, fail-closed on identity).
* When the header is missing OR invalid, a UUID4 is generated with
  dashes stripped (32 hex chars; always passes the regex).
* The resolved value is stored on ``request.state.request_id`` for
  downstream handlers (the audit emitter in Step 4+) and echoed back as
  the ``X-Request-ID`` response header so clients can correlate.

Rationale for the regex: the audit DB column is ``VARCHAR(64)``; the
value travels through HTTP headers and structured logs, so forbidding
whitespace, quotes and control characters keeps serialization trivial
and prevents header-injection via a crafted ``X-Request-ID``. 8
characters is the floor for meaningful uniqueness in a log, 64 is the
ceiling that matches the DB.
"""

from __future__ import annotations

import re
import uuid
from typing import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import Response

HEADER_NAME = "X-Request-ID"
# ASCII-alphanumeric + underscore + hyphen; 8..64 chars inclusive.
REQUEST_ID_REGEX = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _generate() -> str:
    return uuid.uuid4().hex


def _resolve(incoming: str | None) -> str:
    if incoming and REQUEST_ID_REGEX.fullmatch(incoming):
        return incoming
    return _generate()


async def request_id_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    rid = _resolve(request.headers.get(HEADER_NAME))
    request.state.request_id = rid
    response = await call_next(request)
    response.headers[HEADER_NAME] = rid
    return response


__all__ = ["HEADER_NAME", "REQUEST_ID_REGEX", "request_id_middleware"]
