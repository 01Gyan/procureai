"""Local-disk document storage.

Hidden behind a thin ``DocumentStore`` interface so the API layer stays the same when
local disk is swapped for S3-compatible storage at deploy time. Tests inject a store
rooted at a temp directory via the ``get_document_store`` dependency.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from fastapi import UploadFile, status

from app.config import get_settings

# File-extension allowlist. Kept narrow to the formats ProcureAI will parse
# (BOQs, quotations, datasheets). Extend here with a reason, not silently.
ALLOWED_EXTENSIONS: set[str] = {".pdf", ".xlsx", ".xls", ".csv", ".docx", ".doc"}

# Hard upload cap. 25 MB covers large datasheets without stressing the parser
# layer or in-memory test clients.
MAX_FILE_SIZE_BYTES: int = 25 * 1024 * 1024

_BACKEND_DIR = Path(__file__).resolve().parent.parent  # .../backend
_DEFAULT_STORAGE_ROOT = _BACKEND_DIR / "storage"


def _default_root() -> Path:
    """Resolve the store root from settings; falls back to backend/storage/."""
    override = get_settings().storage_root.strip()
    return Path(override) if override else _DEFAULT_STORAGE_ROOT


class DocumentStorageError(Exception):
    """An upload could not be accepted; carries the HTTP status to return."""

    def __init__(self, message: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class StoredFile:
    original_filename: str
    storage_ref: str  # Filename relative to ``DocumentStore.root``.
    size_bytes: int


class DocumentStore:
    """Local-disk implementation. Writes files under ``root`` with UUID names."""

    _default: ClassVar["DocumentStore | None"] = None

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root is not None else _default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    @classmethod
    def default(cls) -> "DocumentStore":
        if cls._default is None:
            cls._default = cls()
        return cls._default

    def save(self, upload: UploadFile) -> StoredFile:
        safe_name = os.path.basename((upload.filename or "").strip())
        if not safe_name:
            raise DocumentStorageError("Uploaded file has no filename.")
        ext = Path(safe_name).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise DocumentStorageError(
                f"Unsupported file extension '{ext}'. Allowed: "
                f"{', '.join(sorted(ALLOWED_EXTENSIONS))}.",
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            )

        storage_name = f"{uuid.uuid4().hex}{ext}"
        target = self.root / storage_name

        total = 0
        chunk_size = 1 * 1024 * 1024  # 1 MiB
        try:
            with target.open("wb") as out:
                while True:
                    chunk = upload.file.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    # Read the module-level cap each iteration so tests can
                    # shrink it with ``monkeypatch.setattr``.
                    if total > MAX_FILE_SIZE_BYTES:
                        raise DocumentStorageError(
                            f"File exceeds the "
                            f"{MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB limit.",
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        )
                    out.write(chunk)
        except DocumentStorageError:
            target.unlink(missing_ok=True)
            raise
        except Exception:
            target.unlink(missing_ok=True)
            raise

        if total == 0:
            target.unlink(missing_ok=True)
            raise DocumentStorageError("Uploaded file is empty.")

        return StoredFile(
            original_filename=safe_name,
            storage_ref=storage_name,
            size_bytes=total,
        )


def get_document_store() -> DocumentStore:
    """FastAPI dependency. Tests override this to point at a temp directory."""
    return DocumentStore.default()
