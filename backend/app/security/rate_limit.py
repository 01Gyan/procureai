"""In-process fixed-window rate limiter — tiny, dependency-free.

Scope: throttle how often a given caller-supplied key may attempt an
action within a window. Used by the T31 MVP-3 login endpoint (Phase 3.4)
against a normalised ``(email_lower, ip)`` identifier. The limiter does
not know what a key means; it only counts.

**State is per-process.** Two uvicorn workers do not share counters; two
machines behind a load balancer do not share counters. This is a
deliberate MVP shortcut — swap for Redis (or a shared store) once
deployment scale requires it. Do not rely on this for site-wide
anti-abuse — it is a login-UX guard, not a security boundary.

The caller must never pass an untrusted client-supplied organisation id,
user id, or any other value that would let an attacker evict a legitimate
caller's bucket. Supply a server-side identifier such as
``f"{email_lower}|{client_ip}"``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable


@dataclass
class _Bucket:
    """One key's counter inside its current fixed window."""

    window_start: float
    count: int


class FixedWindowRateLimiter:
    """Fixed-window per-key rate limiter.

    Policy:
        - At most ``max_attempts`` ``allow()`` calls return True within
          any window of ``window_seconds`` seconds, counted from the
          first attempt of that window.
        - The window restarts the next time a key is seen after its
          window expired (not on a background timer).
        - ``reset(key)`` immediately clears the counter — call it on a
          successful login so the user does not stay throttled.

    Time source is injectable for deterministic tests. The default is
    ``time.monotonic`` (jump-free across NTP adjustments and timezone
    changes). Never use wall clock here.

    Thread-safe: a single mutex guards every mutation. The critical
    section is O(1) except during the occasional stale-key sweep, which
    runs lazily only when BOTH (a) the state size crosses
    ``sweep_threshold`` and (b) at least ``sweep_cooldown_seconds`` of
    monotonic time have elapsed since the previous sweep. The cooldown
    caps total sweep work at O(n / cooldown) regardless of how fast
    unique keys arrive.

    The threshold is a sweep trigger, not a hard eviction cap. Active
    unique keys legitimately within their window may temporarily
    exceed ``sweep_threshold`` between sweeps — the limiter is not a
    memory-bounded cache. Operators that need a strict cap should
    front the service with a shared store (Redis) and evict there.
    """

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 900,
        *,
        time_func: Callable[[], float] = time.monotonic,
        sweep_threshold: int = 1024,
        sweep_cooldown_seconds: float = 60.0,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        if not isinstance(sweep_threshold, int) or sweep_threshold < 1:
            raise ValueError("sweep_threshold must be a positive integer")
        if sweep_cooldown_seconds < 0:
            raise ValueError("sweep_cooldown_seconds must be >= 0")
        self._max = max_attempts
        self._window = float(window_seconds)
        self._now = time_func
        self._sweep_threshold = sweep_threshold
        self._sweep_cooldown = float(sweep_cooldown_seconds)
        self._state: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        # Scheduled so the first qualifying call is always allowed to sweep.
        self._last_sweep: float = self._now() - self._sweep_cooldown
        # Counter exposed for tests; never read in production code paths.
        self._sweeps: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def allow(self, key: str) -> bool:
        """Record an attempt for ``key`` and return whether it is allowed.

        Returns True for the first ``max_attempts`` calls inside a
        window and False for any further call until the window expires.
        """
        if not isinstance(key, str) or not key:
            # Treat garbage keys as "denied" rather than raising — the
            # caller is the login endpoint, not user code.
            return False
        now = self._now()
        with self._lock:
            bucket = self._state.get(key)
            if bucket is None or (now - bucket.window_start) >= self._window:
                self._state[key] = _Bucket(window_start=now, count=1)
                self._maybe_sweep(now)
                return True
            if bucket.count < self._max:
                bucket.count += 1
                return True
            return False

    def reset(self, key: str) -> None:
        """Drop the bucket for ``key`` so the next ``allow()`` starts a
        fresh window. Call on successful login or in test teardown.
        """
        with self._lock:
            self._state.pop(key, None)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _maybe_sweep(self, now: float) -> None:
        """Drop every bucket whose window has expired, if the state has
        grown past ``sweep_threshold`` AND the cooldown since the last
        sweep has elapsed. Caller must hold ``self._lock``.

        Bounds total sweep cost at O(n / sweep_cooldown_seconds): a
        burst of unique keys can only provoke one sweep per cooldown
        window, not one per insertion.
        """
        if len(self._state) <= self._sweep_threshold:
            return
        if (now - self._last_sweep) < self._sweep_cooldown:
            return
        stale = [
            k
            for k, b in self._state.items()
            if (now - b.window_start) >= self._window
        ]
        for k in stale:
            self._state.pop(k, None)
        self._last_sweep = now
        self._sweeps += 1


__all__ = ["FixedWindowRateLimiter"]
