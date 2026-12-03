"""T31 MVP-3 Phase 3.2 — FixedWindowRateLimiter unit tests.

Pure unit tests, no DB, no fixtures, no real sleeping. The clock is
controlled through ``time_func`` injection so every test is
deterministic and fast.
"""

from __future__ import annotations

import threading

import pytest

from app.security.rate_limit import FixedWindowRateLimiter


class FakeClock:
    """Monotonic-like clock whose value only moves when ``advance()`` is
    called. Returned value is a float (matches ``time.monotonic``).
    """

    def __init__(self, start: float = 0.0) -> None:
        self._t = start

    def __call__(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("clock cannot go backwards")
        self._t += seconds


def _limiter(clock: FakeClock, **overrides) -> FixedWindowRateLimiter:
    kwargs: dict = dict(max_attempts=5, window_seconds=900, time_func=clock)
    kwargs.update(overrides)
    return FixedWindowRateLimiter(**kwargs)


# ---- Policy ---------------------------------------------------------------


def test_first_five_attempts_are_allowed():
    clock = FakeClock()
    rl = _limiter(clock)
    assert [rl.allow("k") for _ in range(5)] == [True] * 5


def test_sixth_attempt_is_denied_inside_window():
    clock = FakeClock()
    rl = _limiter(clock)
    for _ in range(5):
        assert rl.allow("k") is True
    assert rl.allow("k") is False
    assert rl.allow("k") is False  # still denied


def test_attempt_allowed_again_after_window_expires():
    clock = FakeClock()
    rl = _limiter(clock)
    for _ in range(5):
        assert rl.allow("k") is True
    assert rl.allow("k") is False
    clock.advance(900)  # exactly at the window boundary — new window starts
    assert rl.allow("k") is True
    # And the new window gets its own five allowances.
    assert [rl.allow("k") for _ in range(4)] == [True] * 4
    assert rl.allow("k") is False


def test_attempt_still_denied_one_second_before_window_expires():
    clock = FakeClock()
    rl = _limiter(clock)
    for _ in range(5):
        rl.allow("k")
    clock.advance(899)
    assert rl.allow("k") is False
    clock.advance(1)
    assert rl.allow("k") is True


# ---- Reset ----------------------------------------------------------------


def test_reset_clears_a_single_key():
    clock = FakeClock()
    rl = _limiter(clock)
    for _ in range(5):
        rl.allow("k")
    assert rl.allow("k") is False
    rl.reset("k")
    assert [rl.allow("k") for _ in range(5)] == [True] * 5
    assert rl.allow("k") is False


def test_reset_of_unknown_key_is_noop():
    clock = FakeClock()
    rl = _limiter(clock)
    rl.reset("never-seen")  # must not raise
    assert rl.allow("never-seen") is True


# ---- Key independence -----------------------------------------------------


def test_different_keys_have_independent_limits():
    clock = FakeClock()
    rl = _limiter(clock)
    for _ in range(5):
        assert rl.allow("a") is True
    # "a" is now exhausted, but "b" starts fresh.
    assert rl.allow("a") is False
    assert [rl.allow("b") for _ in range(5)] == [True] * 5
    assert rl.allow("b") is False
    # Still independent after the b exhaustion.
    assert rl.allow("a") is False
    rl.reset("a")
    assert rl.allow("a") is True
    assert rl.allow("b") is False  # b still exhausted


# ---- Input hygiene --------------------------------------------------------


def test_non_string_or_empty_key_is_denied_without_raising():
    clock = FakeClock()
    rl = _limiter(clock)
    assert rl.allow("") is False
    assert rl.allow(None) is False  # type: ignore[arg-type]
    assert rl.allow(42) is False  # type: ignore[arg-type]
    # Garbage keys must not pollute state.
    assert rl.allow("real-key") is True


# ---- Construction guards --------------------------------------------------


def test_invalid_max_attempts_rejected():
    with pytest.raises(ValueError):
        FixedWindowRateLimiter(max_attempts=0)


def test_invalid_window_rejected():
    with pytest.raises(ValueError):
        FixedWindowRateLimiter(window_seconds=0)


def test_invalid_sweep_threshold_rejected():
    for bad in (0, -1, 1.5, "10", None):
        with pytest.raises(ValueError):
            FixedWindowRateLimiter(sweep_threshold=bad)  # type: ignore[arg-type]


def test_invalid_sweep_cooldown_rejected():
    with pytest.raises(ValueError):
        FixedWindowRateLimiter(sweep_cooldown_seconds=-1)


# ---- Stale-key sweep ------------------------------------------------------


def test_sweep_drops_expired_keys_after_threshold():
    clock = FakeClock()
    # Small threshold so the test can trip the sweep deterministically.
    # Zero cooldown so this test exercises the threshold mechanic alone.
    rl = _limiter(clock, sweep_threshold=4, sweep_cooldown_seconds=0)

    for k in ("k1", "k2", "k3", "k4"):
        rl.allow(k)
    assert len(rl._state) == 4  # below threshold — no sweep yet
    clock.advance(900)  # all four windows now expired

    # Insert a fresh key; size crosses the threshold, sweep runs, and
    # the four expired keys are dropped.
    rl.allow("fresh")
    assert set(rl._state) == {"fresh"}


def test_sweep_cooldown_limits_sweeps_during_unique_key_burst():
    # With a cooldown, a burst of unique keys past the threshold must
    # NOT trigger a sweep per insertion.
    clock = FakeClock()
    rl = _limiter(
        clock,
        sweep_threshold=4,
        sweep_cooldown_seconds=60,
    )
    # Fill above the threshold with fresh (non-expired) keys.
    for i in range(10):
        rl.allow(f"k{i}")
    # Nothing is expired, so even if a sweep ran, no key would be dropped.
    # The key assertion: the sweep attempt count is at most one, not N.
    assert rl._sweeps <= 1


def test_sweep_cooldown_allows_eventual_cleanup_after_cooldown_elapses():
    clock = FakeClock()
    rl = _limiter(
        clock,
        sweep_threshold=4,
        sweep_cooldown_seconds=60,
    )
    # Populate above the threshold with keys that will all expire.
    for i in range(10):
        rl.allow(f"stale{i}")
    sweeps_after_burst = rl._sweeps
    # Expire every bucket and wait for the cooldown.
    clock.advance(900 + 60)
    # Next qualifying call must perform the deferred sweep.
    rl.allow("fresh")
    assert rl._sweeps == sweeps_after_burst + 1
    # Every expired key is gone; only the fresh key remains.
    assert set(rl._state) == {"fresh"}


def test_sweep_does_not_run_when_state_below_threshold():
    # The cooldown is zero so only the size predicate gates sweeps.
    clock = FakeClock()
    rl = _limiter(clock, sweep_threshold=1024, sweep_cooldown_seconds=0)
    for i in range(50):
        rl.allow(f"k{i}")
    assert rl._sweeps == 0


# ---- Thread safety --------------------------------------------------------


def test_concurrent_attempts_never_exceed_max():
    # Many threads racing on the same key must observe exactly `max`
    # True returns and the rest False. This exercises the mutex.
    clock = FakeClock()
    rl = _limiter(clock, max_attempts=50, window_seconds=900)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        allowed = rl.allow("shared-key")
        with lock:
            results.append(allowed)

    threads = [threading.Thread(target=worker) for _ in range(200)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(True) == 50
    assert results.count(False) == 150
