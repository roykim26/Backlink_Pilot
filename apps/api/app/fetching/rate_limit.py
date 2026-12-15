from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import Settings
from app.models import AppSetting

DOMAIN_PREFIX = "fetch_rate:domain:"
GLOBAL_KEY = "fetch_rate:global"


@dataclass
class RateLimitDecision:
    allowed: bool
    code: str | None = None
    message: str | None = None
    retryable: bool = False
    retry_after_seconds: int = 0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def reserve_fetch_slot(
    db: Session,
    host: str,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> RateLimitDecision:
    """Check and reserve one polite-fetch slot for a host (persisted in app_settings).

    Counters are committed immediately so row locks are not held during the network
    request. Limits of 0 mean unlimited (not recommended in production).
    """
    current = now or _utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    host = host.strip().lower()
    tz = ZoneInfo(settings.app_timezone)
    local = current.astimezone(tz)
    day_key = local.strftime("%Y-%m-%d")
    hour_key = local.strftime("%Y-%m-%dT%H")
    next_hour = (local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).astimezone(timezone.utc)
    next_day = (local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone(timezone.utc)

    def deny(code: str, message: str, retryable: bool, retry_after: int) -> RateLimitDecision:
        db.commit()  # release row locks, persist nothing for the denied attempt
        return RateLimitDecision(False, code, message, retryable=retryable, retry_after_seconds=retry_after)

    global_row = db.get(AppSetting, GLOBAL_KEY, with_for_update=True)
    if global_row is None:
        global_row = AppSetting(key=GLOBAL_KEY, value={"window_hour": hour_key, "count": 0})
        db.add(global_row)
        db.flush()
    global_value = dict(global_row.value or {})
    if global_value.get("window_hour") != hour_key:
        global_count = 0
    else:
        global_count = int(global_value.get("count") or 0)
    if settings.fetch_global_hourly_limit > 0 and global_count >= settings.fetch_global_hourly_limit:
        wait = max(1, int((next_hour - current).total_seconds()))
        return deny(
            "RATE_LIMITED_GLOBAL_HOURLY",
            f"全局每小时抓取上限已达 {settings.fetch_global_hourly_limit} 次，稍后再试",
            retryable=False,
            retry_after=wait,
        )

    domain_key = DOMAIN_PREFIX + host
    domain_row = db.get(AppSetting, domain_key, with_for_update=True)
    if domain_row is None:
        domain_row = AppSetting(key=domain_key, value={"window_date": day_key, "count": 0})
        db.add(domain_row)
        db.flush()
    domain_value = dict(domain_row.value or {})
    domain_count = int(domain_value.get("count") or 0) if domain_value.get("window_date") == day_key else 0
    last_at = _parse_iso(domain_value.get("last_at"))
    if settings.fetch_per_domain_min_interval_seconds > 0 and last_at is not None:
        elapsed = (current - last_at).total_seconds()
        if elapsed < settings.fetch_per_domain_min_interval_seconds:
            wait = int(settings.fetch_per_domain_min_interval_seconds - elapsed) + 1
            return deny(
                "RATE_LIMITED_DOMAIN_INTERVAL",
                f"距离上次抓取该域名不足 {settings.fetch_per_domain_min_interval_seconds} 秒",
                retryable=True,
                retry_after=wait,
            )
    if settings.fetch_per_domain_daily_limit > 0 and domain_count >= settings.fetch_per_domain_daily_limit:
        wait = max(1, int((next_day - current).total_seconds()))
        return deny(
            "RATE_LIMITED_DOMAIN_DAILY",
            f"该域名今日抓取次数已达上限 {settings.fetch_per_domain_daily_limit} 次",
            retryable=False,
            retry_after=wait,
        )

    global_row.value = {"window_hour": hour_key, "count": global_count + 1, "updated_at": current.isoformat()}
    domain_row.value = {
        "window_date": day_key,
        "count": domain_count + 1,
        "last_at": current.isoformat(),
        "updated_at": current.isoformat(),
    }
    db.commit()
    return RateLimitDecision(True)