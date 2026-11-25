"""Application configuration.

Settings are loaded from environment variables (and an optional local ``.env`` file)
using pydantic-settings. No secrets are hard-coded here. Copy ``.env.example`` to ``.env``
and fill in values as real services are added.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchor the .env lookup to backend/, so it works whether the process was started
# from backend/, from the repo root, or via Alembic's own entry point.
_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Typed application settings read from the environment.

    Only non-secret, safe defaults live here. Anything sensitive (database URLs, keys)
    must come from the environment / ``backend/.env`` and is intentionally left empty by
    default.
    """

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # General
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000

    # Database. Empty by default; set via DATABASE_URL in backend/.env.
    # Expected format: postgresql+psycopg://user:password@host:port/dbname
    database_url: str = ""

    # Authentication (Phase 1). Up to 5 independent accounts via numbered env
    # vars PROCUREAI_USER_i_USERNAME / _PASSWORD. Secrets are never logged.
    procureai_user_1_username: str = ""
    procureai_user_1_password: str = ""
    procureai_user_2_username: str = ""
    procureai_user_2_password: str = ""
    procureai_user_3_username: str = ""
    procureai_user_3_password: str = ""
    procureai_user_4_username: str = ""
    procureai_user_4_password: str = ""
    procureai_user_5_username: str = ""
    procureai_user_5_password: str = ""
    procureai_session_secret: str = ""
    procureai_session_ttl_seconds: int = 28800  # 8 hours

    # Comma-separated list of allowed CORS origins. Production MUST set this.
    allowed_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # Document-store root. Empty string = use the baked-in default
    # (backend/storage/). Set STORAGE_ROOT to override, e.g. to a mounted
    # persistent disk path. The directory is created on first use.
    storage_root: str = ""

    def credentials(self) -> dict[str, str]:
        """Return {username: password} for every fully-configured slot.

        Raises RuntimeError on misconfiguration: a slot with exactly one of
        username/password set, or duplicate usernames across slots. Both
        fields empty means "slot unused" and is skipped silently.
        """
        pairs: list[tuple[int, str, str]] = []
        for i in range(1, 6):
            u = getattr(self, f"procureai_user_{i}_username")
            p = getattr(self, f"procureai_user_{i}_password")
            if not u and not p:
                continue
            if not u or not p:
                raise RuntimeError(
                    f"auth slot {i} is half-configured: both "
                    f"PROCUREAI_USER_{i}_USERNAME and "
                    f"PROCUREAI_USER_{i}_PASSWORD must be set together."
                )
            pairs.append((i, u, p))
        seen: dict[str, int] = {}
        for i, u, _p in pairs:
            if u in seen:
                raise RuntimeError(
                    f"duplicate username in auth slots {seen[u]} and {i}: "
                    f"usernames must be unique."
                )
            seen[u] = i
        return {u: p for _i, u, p in pairs}


def get_settings() -> Settings:
    """Return application settings.

    Kept as a function so it can later be wrapped with caching or overridden in tests.
    """

    return Settings()
