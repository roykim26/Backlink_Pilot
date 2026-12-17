"""Worker configuration loaded from environment variables (fail-fast)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

logger = logging.getLogger("backlink_worker.config")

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
    api_internal_url: str = "http://api:8101"
    internal_api_token: str = ""
    job_lock_timeout_minutes: int = 10
    workflow_scheduler_interval_seconds: int = 60

    @property
    def scheduler_interval_seconds(self) -> int:
        """Backward-compatible alias for the effective workflow scheduler interval."""
        return self.workflow_scheduler_interval_seconds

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
            lock_minutes = int(source.get("JOB_LOCK_TIMEOUT_MINUTES", "10"))
            raw_workflow_interval = source.get("WORKFLOW_SCHEDULER_INTERVAL_SECONDS")
            raw_legacy_interval = source.get("LINK_SCHEDULER_INTERVAL_SECONDS")
            scheduler_source = "WORKFLOW_SCHEDULER_INTERVAL_SECONDS"
            legacy_fallback = False
            if raw_workflow_interval is None or raw_workflow_interval.strip() == "":
                if raw_legacy_interval is not None and raw_legacy_interval.strip() != "":
                    raw_workflow_interval = raw_legacy_interval
                    scheduler_source = "LINK_SCHEDULER_INTERVAL_SECONDS"
                    legacy_fallback = True
                else:
                    raw_workflow_interval = "60"
                    scheduler_source = "default"
            scheduler_interval = int(raw_workflow_interval)
        except ValueError as exc:
            raise ConfigError(
                "WORKER_POLL_INTERVAL_SECONDS, WORKER_CONCURRENCY, JOB_LOCK_TIMEOUT_MINUTES and WORKFLOW_SCHEDULER_INTERVAL_SECONDS (or LINK_SCHEDULER_INTERVAL_SECONDS) must be integers"
            ) from exc
        if not 1 <= poll <= 300:
            raise ConfigError("WORKER_POLL_INTERVAL_SECONDS must be between 1 and 300")
        if not 1 <= concurrency <= 4:
            raise ConfigError("WORKER_CONCURRENCY must be between 1 and 4")
        if not 1 <= lock_minutes <= 120:
            raise ConfigError("JOB_LOCK_TIMEOUT_MINUTES must be between 1 and 120")
        if not 0 <= scheduler_interval <= 86400:
            raise ConfigError("WORKFLOW_SCHEDULER_INTERVAL_SECONDS (or LINK_SCHEDULER_INTERVAL_SECONDS) must be between 0 and 86400 (0 disables)")
        if legacy_fallback:
            logger.warning(
                "WORKFLOW_SCHEDULER_INTERVAL_SECONDS is not set; falling back to deprecated "
                "LINK_SCHEDULER_INTERVAL_SECONDS (effective scheduler interval=%s seconds). "
                "Set WORKFLOW_SCHEDULER_INTERVAL_SECONDS=60 in production.",
                scheduler_interval,
            )
        elif (
            raw_legacy_interval is not None
            and raw_legacy_interval.strip() != ""
            and scheduler_source == "WORKFLOW_SCHEDULER_INTERVAL_SECONDS"
        ):
            logger.warning(
                "LINK_SCHEDULER_INTERVAL_SECONDS is deprecated and ignored because "
                "WORKFLOW_SCHEDULER_INTERVAL_SECONDS is set (effective scheduler interval=%s seconds).",
                scheduler_interval,
            )

        api_internal_url = (source.get("API_INTERNAL_URL") or "http://api:8101").strip().rstrip("/")
        if not api_internal_url.startswith(("http://", "https://")):
            raise ConfigError("API_INTERNAL_URL must start with http:// or https://")

        token = (source.get("INTERNAL_API_TOKEN") or "").strip()
        if not token or "CHANGE_ME" in token or len(token) < 16:
            raise ConfigError("INTERNAL_API_TOKEN is missing, a placeholder, or too short (min 16 chars)")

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
            api_internal_url=api_internal_url,
            internal_api_token=token,
            job_lock_timeout_minutes=lock_minutes,
            workflow_scheduler_interval_seconds=scheduler_interval,
        )
