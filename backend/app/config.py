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


def get_settings() -> Settings:
    """Return application settings.

    Kept as a function so it can later be wrapped with caching or overridden in tests.
    """

    return Settings()
