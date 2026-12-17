import pytest
from pydantic import ValidationError

from app.config import Settings

BASE = dict(
    _env_file=None,
    secret_key="s" * 48,
    internal_api_token="i" * 48,
    database_url="postgresql+psycopg://user:pass@localhost:5432/db",
)


def test_valid_baseline():
    settings = Settings(**BASE)
    assert settings.auto_submit_enabled is False
    assert settings.login_max_failed_attempts == 5
    assert settings.trusted_proxies == ""
    assert settings.login_ip_window_minutes == 15
    assert settings.login_ip_max_failed_attempts == 20
    assert settings.login_ip_lock_minutes == 15
    assert settings.login_distributed_max_failed_attempts == 10


def test_trusted_proxies_accepts_ip_and_cidr_and_rejects_garbage():
    settings = Settings(**{**BASE, "trusted_proxies": "127.0.0.1/32, ::1, 10.0.0.0/8"})
    assert settings.trusted_proxies.startswith("127.0.0.1/32")
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "trusted_proxies": "not-an-ip"})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "trusted_proxies": "10.0.0.0/99"})


def test_login_rate_limit_ranges_are_validated():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "login_ip_max_failed_attempts": 2})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "login_ip_lock_minutes": 0})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "login_distributed_max_failed_attempts": 2})


def test_rejects_short_or_placeholder_secret():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "secret_key": "short"})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "secret_key": "CHANGE_ME" * 10})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "internal_api_token": "x" * 10})


def test_rejects_placeholder_database_url():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "database_url": "postgresql+psycopg://u:CHANGE_ME@postgres:5432/db"})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "database_url": "sqlite:///tmp.db"})


@pytest.mark.parametrize("name", ["auto_submit_enabled", "auto_register_enabled", "auto_email_enabled"])
def test_rejects_automation_switches(name):
    with pytest.raises(ValidationError):
        Settings(**{**BASE, name: True})


def test_production_requires_secure_cookie():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "app_env": "production", "cookie_secure": False})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "app_env": "production", "cookie_secure": True})
    settings = Settings(
        **{**BASE, "app_env": "production", "cookie_secure": True, "trusted_proxies": "172.28.0.0/16"}
    )
    assert settings.cookie_secure is True


def test_trusted_proxies_rejects_wildcard_networks():
    for wildcard in ("0.0.0.0/0", "::/0", "10.0.0.0/8, 0.0.0.0/0"):
        with pytest.raises(ValidationError):
            Settings(**{**BASE, "trusted_proxies": wildcard})


def test_paid_providers_require_budget():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "ai_enabled": True, "ai_daily_request_limit": 10})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "brave_search_enabled": True, "external_api_daily_cost_limit_usd": 0, "external_api_monthly_cost_limit_usd": 5})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "ai_enabled": True, "external_api_daily_cost_limit_usd": 2, "external_api_monthly_cost_limit_usd": 10, "ai_daily_request_limit": 0})
    ok = Settings(**{**BASE, "ai_enabled": True, "external_api_daily_cost_limit_usd": 2, "external_api_monthly_cost_limit_usd": 10, "ai_daily_request_limit": 10})
    assert ok.ai_enabled is True
