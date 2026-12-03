"""Argon2id password hashing — tiny wrapper around ``argon2-cffi``.

Scope: only ``hash_password`` and ``verify_password``. No login, no
sessions, no DB access, no logging of passwords or hashes.

Argon2 parameters are the library's defaults: Argon2id variant, which
meets OWASP 2024 guidance for interactive logins. We deliberately do
not override them in MVP-3 — tuning belongs in a dedicated hardware
benchmark task once real traffic shape is known.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

# One hasher instance is thread-safe and reusable. Keeping it module-level
# avoids re-parsing the Argon2 parameters on every call.
_HASHER = PasswordHasher()


def hash_password(password: str) -> str:
    """Return a PHC-encoded Argon2id hash of ``password``.

    Rejects an empty password with ``ValueError`` and a non-string
    password with ``TypeError``. The input is never stripped or
    otherwise normalised — leading or trailing spaces are valid
    password characters.

    Callers must never persist the plaintext ``password`` alongside the
    returned hash. The hash string is safe to store as-is in a
    ``VARCHAR(255)`` column (``app_user.password_hash``).
    """
    if not isinstance(password, str):
        raise TypeError(
            f"password must be str, got {type(password).__name__}"
        )
    if password == "":
        raise ValueError("password must not be empty")
    return _HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return True iff ``password`` matches ``password_hash``.

    Returns False for a password mismatch, a malformed / truncated /
    empty hash, and for non-string inputs. Does not re-raise argon2's
    internal exception types — the boundary stays binary. Callers that
    need to distinguish "never had a hash" from "wrong password" must do
    so before calling this function (e.g. by checking ``user is None``
    first).
    """
    if not isinstance(password, str) or not isinstance(password_hash, str):
        return False
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


__all__ = ["hash_password", "verify_password"]
