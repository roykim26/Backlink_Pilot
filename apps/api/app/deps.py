from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.errors import AppError
from app.models import User, UserSession
from app.security import constant_time_equals, hash_token

ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class AuthContext:
    user: User
    session: UserSession


def client_ip(request: Request) -> str | None:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return None


def request_id_of(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return str(value) if value else None


def get_current_auth(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise AppError(401, "AUTH_REQUIRED", "请先登录")
    now = utcnow()
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if session is None or session.revoked_at is not None:
        raise AppError(401, "AUTH_REQUIRED", "登录状态已失效，请重新登录")
    if session.expires_at <= now:
        session.revoked_at = now
        db.commit()
        raise AppError(401, "SESSION_EXPIRED", "登录已过期，请重新登录")
    idle_deadline = session.last_seen_at + timedelta(minutes=settings.session_idle_timeout_minutes)
    if idle_deadline <= now:
        session.revoked_at = now
        db.commit()
        raise AppError(401, "SESSION_EXPIRED", "长时间未操作，登录已过期，请重新登录")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "AUTH_REQUIRED", "账号不可用，请联系管理员")
    session.last_seen_at = now
    db.commit()
    return AuthContext(user=user, session=session)


def require_csrf(
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    header = request.headers.get(settings.csrf_header_name)
    cookie = request.cookies.get(settings.csrf_cookie_name)
    if not header or not cookie or not constant_time_equals(header, cookie):
        raise AppError(403, "CSRF_INVALID", "CSRF 校验失败，请刷新页面后重试")
    if not constant_time_equals(hash_token(header), auth.session.csrf_secret):
        raise AppError(403, "CSRF_INVALID", "CSRF 校验失败，请刷新页面后重试")
    return auth


def require_role(*roles: str):
    def checker(auth: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if auth.user.role not in roles:
            raise AppError(403, "FORBIDDEN", "当前账号没有执行该操作的权限")
        return auth

    return checker

