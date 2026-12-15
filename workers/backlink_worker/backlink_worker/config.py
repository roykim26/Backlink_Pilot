"""Worker configuration loaded from environment variables (fail-fast)."""

from __future__ import annotations

import os
from dataclasses import dataclass

FORBIDDEN_AUTO_FLAGS = (
    "AUTO_SUBMIT_ENABLED",
    "AUTO_REGISTER_ENABLED",
    "AUTO_EMAIL_ENABLED",
)


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or unsafe."""


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(url: str) -> str:
    """psycopg.connect() does not understand the SQLAlchemy driver suffix."""
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://"):]
    if url.startswith("postgresql://"):
        return url
    raise ConfigError("DATABASE_URL must start with postgresql+psycopg:// or postgresql://")


@dataclass(frozen=True)
class WorkerConfig:
    app_env: str
    database_url: str
    poll_interval_seconds: int
    concurrency: int
    log_level: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "WorkerConfig":
        source = os.environ if env is None else env
        for flag in FORBIDDEN_AUTO_FLAGS:
            if _parse_bool(source.get(flag)):
                raise ConfigError(f"{flag} must stay false: automated external submission/registration/email is forbidden")

        raw_url = (source.get("DATABASE_URL") or "").strip()
        if not raw_url or "CHANGE_ME" in raw_url:
            raise ConfigError("DATABASE_URL is missing or still uses a placeholder password")
        database_url = normalize_database_url(raw_url)

        try:
            poll = int(source.get("WORKER_POLL_INTERVAL_SECONDS", "5"))
            concurrency = int(source.get("WORKER_CONCURRENCY", "1"))
        except ValueError as exc:
            raise ConfigError("WORKER_POLL_INTERVAL_SECONDS and WORKER_CONCURRENCY must be integers") from exc
        if not 1 <= poll <= 300:
            raise ConfigError("WORKER_POLL_INTERVAL_SECONDS must be between 1 and 300")
        if not 1 <= concurrency <= 4:
            raise ConfigError("WORKER_CONCURRENCY must be between 1 and 4")

        app_env = (source.get("APP_ENV") or "development").strip().lower()
        if app_env not in {"development", "test", "production"}:
            raise ConfigError("APP_ENV must be development, test or production")
        log_level = (source.get("LOG_LEVEL") or "INFO").strip().upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigError("LOG_LEVEL is invalid")

        return cls(
            app_env=app_env,
            database_url=database_url,
            poll_interval_seconds=poll,
            concurrency=concurrency,
            log_level=log_level,
        )
