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
    settings = Settings(**{**BASE, "app_env": "production", "cookie_secure": True})
    assert settings.cookie_secure is True


def test_paid_providers_require_budget():
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "ai_enabled": True, "ai_daily_request_limit": 10})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "brave_search_enabled": True, "external_api_daily_cost_limit_usd": 0, "external_api_monthly_cost_limit_usd": 5})
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "ai_enabled": True, "external_api_daily_cost_limit_usd": 2, "external_api_monthly_cost_limit_usd": 10, "ai_daily_request_limit": 0})
    ok = Settings(**{**BASE, "ai_enabled": True, "external_api_daily_cost_limit_usd": 2, "external_api_monthly_cost_limit_usd": 10, "ai_daily_request_limit": 10})
    assert ok.ai_enabled is True

