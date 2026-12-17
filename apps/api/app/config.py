from __future__ import annotations

from functools import lru_cache
from ipaddress import ip_network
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
    # 可信反向代理（逗号分隔 IP/CIDR）；为空时忽略 X-Forwarded-For，直接使用 TCP peer 地址
    trusted_proxies: str = ""
    login_ip_window_minutes: int = Field(default=15, ge=1, le=1440)
    login_ip_max_failed_attempts: int = Field(default=20, ge=3, le=1000)
    login_ip_lock_minutes: int = Field(default=15, ge=1, le=1440)
    login_distributed_window_minutes: int = Field(default=15, ge=1, le=1440)
    login_distributed_max_failed_attempts: int = Field(default=10, ge=3, le=1000)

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

    # Sprint 2 发现源配置（免费源默认启用；付费源默认关闭）
    rss_enabled: bool = True
    seed_enabled: bool = True
    csv_enabled: bool = True
    discovery_max_queries_per_day: int = Field(default=20, ge=0, le=10000)
    rss_feed_urls: str = ""
    seed_urls: str = ""
    rss_max_entries_per_feed: int = Field(default=50, ge=1, le=500)
    discovery_csv_max_rows: int = Field(default=500, ge=1, le=5000)
    discovery_csv_max_chars: int = Field(default=200000, ge=1000, le=2000000)
    discovery_max_items_per_run: int = Field(default=200, ge=1, le=2000)

    # 搜索 API 具体参数（与 .env 对齐；启用前需通过校验）
    deepseek_search_api_key: str = ""
    deepseek_search_base_url: str = "https://api.deepseek.com/v1/tools/search"
    deepseek_search_daily_limit: int = Field(default=0, ge=0, le=100000)
    deepseek_search_max_queries_per_run: int = Field(default=10, ge=1, le=100)
    deepseek_search_count_per_query: int = Field(default=10, ge=1, le=50)
    deepseek_search_cost_per_1000_usd: float = Field(default=0.75, ge=0)
    # 搜索调用预留的租约超时；超过后由定时任务按供应商规则回收为 unknown
    search_reservation_timeout_minutes: int = Field(default=15, ge=1, le=1440)
    brave_search_base_url: str = "https://api.search.brave.com/res/v1/web/search"
    brave_search_api_key: str = ""
    brave_search_daily_limit: int = Field(default=0, ge=0, le=100000)
    brave_search_count_per_query: int = Field(default=10, ge=1, le=20)
    brave_search_cost_per_1000_usd: float = Field(default=5.0, ge=0)
    deepseek_api_key: str = ""

    # Sprint 2/3 抓取访问政策（RSS / 后续页面抓取共用）
    fetch_user_agent: str = "BacklinkPilot/1.0"
    fetch_contact_email: str = ""
    fetch_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    fetch_read_timeout_seconds: int = Field(default=15, ge=1, le=120)
    fetch_max_response_bytes: int = Field(default=2097152, ge=1024, le=20000000)
    fetch_max_redirects: int = Field(default=3, ge=0, le=10)

    # Sprint 3 访问政策与 AI 评估（默认关闭付费 AI）
    fetch_respect_robots: bool = True
    fetch_per_domain_min_interval_seconds: int = Field(default=5, ge=0, le=3600)
    fetch_per_domain_daily_limit: int = Field(default=20, ge=0, le=10000)
    fetch_global_hourly_limit: int = Field(default=120, ge=0, le=100000)
    allow_playwright: bool = False
    deepseek_api_base_url: str = "https://api.deepseek.com"
    deepseek_chat_model: str = "deepseek-flash"
    ai_timeout_seconds: int = Field(default=60, ge=5, le=300)
    ai_max_input_chars: int = Field(default=24000, ge=1000, le=100000)
    ai_prompt_version: str = "eval-v1"
    ai_min_confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    ai_input_cost_per_million_usd: float = Field(default=0.27, ge=0)
    ai_output_cost_per_million_usd: float = Field(default=1.10, ge=0)
    ai_max_output_tokens: int = Field(default=2000, ge=200, le=8000)

    # Sprint 5 外链验证、跟进提醒与通知（默认仅站内记录，不自动发送邮件）
    link_verify_interval_days: int = Field(default=7, ge=1, le=365)
    link_missing_alert_threshold: int = Field(default=2, ge=1, le=10)
    followup_wait_days: int = Field(default=7, ge=1, le=365)
    link_scheduler_interval_seconds: int = Field(default=3600, ge=0, le=86400)
    notify_enabled: bool = False
    notify_channel: Literal["none", "in_app", "email", "feishu_webhook"] = "none"
    notify_email_to: str = ""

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
        if self.search_provider not in {"none", "deepseek", "brave"}:
            raise ValueError("SEARCH_PROVIDER 只能是 none / deepseek / brave")
        if self.notify_channel not in {"none", "in_app", "email", "feishu_webhook"}:
            raise ValueError("NOTIFY_CHANNEL 只能是 none / in_app / email / feishu_webhook")
        if self.notify_enabled and self.notify_channel in {"email", "feishu_webhook"}:
            raise ValueError("V1.0 不自动发送外部通知，NOTIFY_CHANNEL 仅支持 none / in_app")
        trusted_entries = [entry.strip() for entry in self.trusted_proxies.split(",") if entry.strip()]
        for entry in trusted_entries:
            try:
                network = ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"TRUSTED_PROXIES 包含无效的 IP/CIDR：{entry}") from exc
            if network.prefixlen == 0:
                raise ValueError("TRUSTED_PROXIES 不允许全放通网段（0.0.0.0/0 或 ::/0）")
        if self.app_env == "production" and not trusted_entries:
            raise ValueError("生产环境必须设置 TRUSTED_PROXIES（填写 API 实际 TCP 对端 Web 容器的 IP/CIDR）")
        if self.search_provider == "deepseek":
            if not self.deepseek_search_enabled:
                raise ValueError("SEARCH_PROVIDER=deepseek 时必须同时设置 DEEPSEEK_SEARCH_ENABLED=true")
            if not (self.deepseek_search_api_key or self.deepseek_api_key):
                raise ValueError("SEARCH_PROVIDER=deepseek 时必须设置 DEEPSEEK_SEARCH_API_KEY 或 DEEPSEEK_API_KEY")
            if self.deepseek_search_daily_limit <= 0:
                raise ValueError("启用 DeepSeek Search 时必须设置 DEEPSEEK_SEARCH_DAILY_LIMIT > 0")
        if self.search_provider == "brave":
            if not self.brave_search_enabled:
                raise ValueError("SEARCH_PROVIDER=brave 时必须同时设置 BRAVE_SEARCH_ENABLED=true")
            if not self.brave_search_api_key:
                raise ValueError("SEARCH_PROVIDER=brave 时必须设置 BRAVE_SEARCH_API_KEY")
            if self.brave_search_daily_limit <= 0:
                raise ValueError("启用 Brave Search 时必须设置 BRAVE_SEARCH_DAILY_LIMIT > 0")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
