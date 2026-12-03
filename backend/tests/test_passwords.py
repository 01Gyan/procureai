"""T31 MVP-3 Phase 3.1 — argon2id wrapper unit tests.

Pure unit tests: no FastAPI, no DB, no fixtures. Verifies only the
two public functions in ``app.security.passwords``.
"""

from __future__ import annotations

import pytest

from app.security.passwords import hash_password, verify_password


def test_hash_then_verify_succeeds():
    pw = "correct horse battery staple"
    h = hash_password(pw)
    assert isinstance(h, str) and h
    assert h != pw  # never returns the plaintext
    assert h.startswith("$argon2id$"), f"unexpected PHC prefix: {h[:20]!r}"
    assert verify_password(pw, h) is True


def test_hash_is_salted_so_same_password_produces_different_hashes():
    pw = "same-password"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1 != h2
    # Both must still verify against the original password.
    assert verify_password(pw, h1) is True
    assert verify_password(pw, h2) is True


def test_wrong_password_returns_false():
    h = hash_password("expected-password")
    assert verify_password("other-password", h) is False


def test_empty_password_does_not_match_nonempty_hash():
    h = hash_password("expected-password")
    assert verify_password("", h) is False


def test_malformed_hash_returns_false_without_raising():
    assert verify_password("any-password", "not-a-real-hash") is False
    assert verify_password("any-password", "") is False
    assert verify_password("any-password", "$argon2id$v=19$") is False  # truncated


def test_verify_never_raises_on_binary_garbage_hash():
    # Non-string-like inputs still return False rather than bubble an exception.
    for bad in ("\x00\x01\x02", "a" * 10_000, "$argon2id$v=19$m=1,t=1,p=1$invalid"):
        assert verify_password("x", bad) is False


# ---- Phase 3.1 correction: explicit input validation on hash_password ------


def test_hash_password_rejects_empty_string():
    with pytest.raises(ValueError):
        hash_password("")


def test_hash_password_rejects_non_string():
    for bad in (None, 42, b"bytes-not-str", ["x"]):
        with pytest.raises(TypeError):
            hash_password(bad)  # type: ignore[arg-type]


def test_hash_password_preserves_leading_and_trailing_whitespace():
    # Spaces are valid password characters and must not be stripped.
    pw = "  spaced  "
    h = hash_password(pw)
    assert verify_password(pw, h) is True
    assert verify_password(pw.strip(), h) is False


def test_verify_password_safe_on_non_string_inputs():
    h = hash_password("expected-password")
    # Non-string passwords return False rather than raise.
    assert verify_password(None, h) is False  # type: ignore[arg-type]
    assert verify_password(42, h) is False  # type: ignore[arg-type]
    # Non-string hash still returns False.
    assert verify_password("expected-password", None) is False  # type: ignore[arg-type]
