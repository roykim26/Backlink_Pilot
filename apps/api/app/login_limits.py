from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import LoginRateLimit

PAIR_SEPARATOR = "|"
STALE_RETENTION = timedelta(days=1)


@dataclass
class FailureOutcome:
    pair_failures: int
    pair_locked: bool
    account_locked: bool
    ip_locked: bool
    account_failures: int


def _pair_subject(ip: str, email: str) -> str:
    return f"{ip}{PAIR_SEPARATOR}{email}"


def _get_or_create_row(db: Session, scope: str, subject: str, now: datetime) -> LoginRateLimit:
    db.execute(
        pg_insert(LoginRateLimit)
        .values(
            scope=scope,
            subject=subject,
            failure_count=0,
            window_started_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["scope", "subject"])
    )
    row = db.scalar(
        select(LoginRateLimit)
        .where(LoginRateLimit.scope == scope, LoginRateLimit.subject == subject)
        .with_for_update()
    )
    assert row is not None
    return row


def _is_locked(row: LoginRateLimit | None, now: datetime, window_minutes: int) -> bool:
    if row is None:
        return False
    if row.locked_until is not None:
        if row.locked_until > now:
            return True
        row.locked_until = None
        row.failure_count = 0
        row.window_started_at = now
        row.updated_at = now
        return False
    if row.window_started_at + timedelta(minutes=window_minutes) <= now:
        row.failure_count = 0
        row.window_started_at = now
        row.updated_at = now
    return False


def _increment(
    db: Session,
    scope: str,
    subject: str,
    now: datetime,
    window_minutes: int,
    threshold: int,
    lock_minutes: int,
) -> tuple[LoginRateLimit, bool]:
    row = _get_or_create_row(db, scope, subject, now)
    if _is_locked(row, now, window_minutes):
        return row, True
    window_end = row.window_started_at + timedelta(minutes=window_minutes)
    if window_end <= now:
        row.failure_count = 0
        row.window_started_at = now
    row.failure_count += 1
    row.updated_at = now
    hit = row.failure_count >= threshold
    if hit and row.locked_until is None:
        row.locked_until = now + timedelta(minutes=lock_minutes)
    return row, hit


def check_login_blocks(db: Session, ip: str, email: str, now: datetime, settings: Settings) -> str | None:
    """返回当前生效的限速范围：ip / ip_account / account。"""
    ip_row = db.scalar(
        select(LoginRateLimit).where(LoginRateLimit.scope == "ip", LoginRateLimit.subject == ip)
    )
    if _is_locked(ip_row, now, settings.login_ip_window_minutes):
        return "ip"
    pair_row = db.scalar(
        select(LoginRateLimit).where(
            LoginRateLimit.scope == "ip_account",
            LoginRateLimit.subject == _pair_subject(ip, email),
        )
    )
    if _is_locked(pair_row, now, settings.login_ip_window_minutes):
        return "ip_account"
    account_row = db.scalar(
        select(LoginRateLimit).where(
            LoginRateLimit.scope == "account",
            LoginRateLimit.subject == email,
        )
    )
    if _is_locked(account_row, now, settings.login_distributed_window_minutes):
        return "account"
    return None


def register_login_failure(
    db: Session,
    ip: str,
    email: str,
    now: datetime,
    settings: Settings,
) -> FailureOutcome:
    ip_row, ip_locked = _increment(
        db,
        "ip",
        ip,
        now,
        settings.login_ip_window_minutes,
        settings.login_ip_max_failed_attempts,
        settings.login_ip_lock_minutes,
    )
    pair_row, pair_locked = _increment(
        db,
        "ip_account",
        _pair_subject(ip, email),
        now,
        settings.login_ip_window_minutes,
        settings.login_max_failed_attempts,
        settings.login_lock_minutes,
    )
    account_row, account_locked = _increment(
        db,
        "account",
        email,
        now,
        settings.login_distributed_window_minutes,
        settings.login_distributed_max_failed_attempts,
        settings.login_lock_minutes,
    )
    return FailureOutcome(
        pair_failures=pair_row.failure_count,
        pair_locked=pair_locked,
        account_locked=account_locked,
        ip_locked=ip_locked,
        account_failures=account_row.failure_count,
    )


def clear_login_limits(db: Session, ip: str, email: str) -> None:
    pair_subject = _pair_subject(ip, email)
    db.execute(
        delete(LoginRateLimit).where(
            or_(
                and_(LoginRateLimit.scope == "ip", LoginRateLimit.subject == ip),
                and_(LoginRateLimit.scope == "ip_account", LoginRateLimit.subject == pair_subject),
                and_(LoginRateLimit.scope == "account", LoginRateLimit.subject == email),
            )
        )
    )


def clear_email_limits(db: Session, email: str) -> None:
    db.execute(
        delete(LoginRateLimit).where(
            or_(
                and_(LoginRateLimit.scope == "account", LoginRateLimit.subject == email),
                and_(
                    LoginRateLimit.scope == "ip_account",
                    LoginRateLimit.subject.endswith(f"{PAIR_SEPARATOR}{email}", autoescape=True),
                ),
            )
        )
    )


def cleanup_expired_limits(db: Session, now: datetime) -> None:
    db.execute(
        delete(LoginRateLimit).where(
            LoginRateLimit.updated_at < now - STALE_RETENTION,
            or_(LoginRateLimit.locked_until.is_(None), LoginRateLimit.locked_until < now),
        )
    )
