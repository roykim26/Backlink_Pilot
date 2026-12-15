from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_MARKERS = ("CHANGE_ME", "changeme", "CHANGE-ME")
REPO_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


def _looks_placeholder(value: str) -> bool:
    return (not value) or any(marker in value for marker in PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "BacklinkPilot"
    app_version: str = "1.0.0"
    app_timezone: str = "Asia/Shanghai"
    app_base_url: str = "http://localhost:8100"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://backlinkpilot:CHANGE_ME@postgres:5432/backlinkpilot"

    secret_key: str = ""
    internal_api_token: str = ""

    session_cookie_name: str = "bp_session"
    csrf_cookie_name: str = "bp_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_hours: int = Field(default=12, ge=1, le=72)
    session_idle_timeout_minutes: int = Field(default=60, ge=5, le=1440)
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict"] = "lax"
    login_max_failed_attempts: int = Field(default=5, ge=3, le=20)
    login_lock_minutes: int = Field(default=15, ge=1, le=1440)

    worker_poll_interval_seconds: int = Field(default=5, ge=1, le=300)
    worker_concurrency: int = Field(default=1, ge=1, le=4)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_lock_timeout_minutes: int = Field(default=10, ge=1, le=120)

    # 付费/外部开关默认全部关闭
    ai_enabled: bool = False
    deepseek_search_enabled: bool = False
    brave_search_enabled: bool = False
    n8n_enabled: bool = False
    ai_daily_request_limit: int = 0
    external_api_daily_cost_limit_usd: float = 0.0
    external_api_monthly_cost_limit_usd: float = 0.0
    search_provider: str = "none"

    # V1.0 硬性业务开关：必须始终为 false
    auto_submit_enabled: bool = False
    auto_register_enabled: bool = False
    auto_email_enabled: bool = False

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if _looks_placeholder(self.secret_key) or len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY 必须为至少 32 字符的随机值（不能使用占位符）")
        if _looks_placeholder(self.internal_api_token) or len(self.internal_api_token) < 32:
            raise ValueError("INTERNAL_API_TOKEN 必须为至少 32 字符的随机值（不能使用占位符）")
        if not self.database_url.startswith("postgresql+psycopg://") or _looks_placeholder(self.database_url):
            raise ValueError("DATABASE_URL 必须是 postgresql+psycopg:// 开头且不含占位密码")
        if self.app_env == "production" and not self.cookie_secure:
            raise ValueError("生产环境必须设置 COOKIE_SECURE=true")
        for name in ("auto_submit_enabled", "auto_register_enabled", "auto_email_enabled"):
            if getattr(self, name):
                raise ValueError(f"{name.upper()}=true 违反 V1.0 硬性业务约束，拒绝启动")
        if (self.ai_enabled or self.deepseek_search_enabled or self.brave_search_enabled or self.search_provider != "none"):
            if self.external_api_daily_cost_limit_usd <= 0 or self.external_api_monthly_cost_limit_usd <= 0:
                raise ValueError("启用付费外部 API 前必须设置正的日/月费用上限（EXTERNAL_API_DAILY_COST_LIMIT_USD / EXTERNAL_API_MONTHLY_COST_LIMIT_USD）")
        if self.ai_enabled and self.ai_daily_request_limit <= 0:
            raise ValueError("AI_ENABLED=true 时必须设置 AI_DAILY_REQUEST_LIMIT > 0")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
