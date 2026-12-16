from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network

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


@lru_cache(maxsize=16)
def _trusted_networks(raw: str) -> tuple[IPv4Network | IPv6Network, ...]:
    networks: list[IPv4Network | IPv6Network] = []
    for entry in raw.split(","):
        entry = entry.strip()
        if entry:
            networks.append(ip_network(entry, strict=False))
    return tuple(networks)


def resolve_client_ip(peer: str | None, forwarded_for: str | None, settings: Settings) -> str | None:
    """按可信代理链解析来源 IP。

    默认不信任任何转发头；只有 TCP peer 位于 TRUSTED_PROXIES 内才解析
    X-Forwarded-For，并从右向左跳过可信代理，取第一个不可信地址（忽略
    客户端可伪造的左侧首值）。无法确认时回退 peer。
    """
    if not peer:
        return None
    peer = peer.strip()
    if not peer:
        return None
    networks = _trusted_networks(settings.trusted_proxies)
    if not networks or not forwarded_for:
        return peer[:64]
    try:
        peer_addr = ip_address(peer)
    except ValueError:
        return peer[:64]
    if not any(peer_addr in network for network in networks):
        return peer[:64]
    for hop in reversed([item.strip() for item in forwarded_for.split(",")]):
        if not hop:
            continue
        try:
            hop_addr = ip_address(hop)
        except ValueError:
            return peer[:64]
        if any(hop_addr in network for network in networks):
            continue
        return str(hop_addr)[:64]
    return peer[:64]


def client_ip(request: Request, settings: Settings | None = None) -> str | None:
    settings = settings or get_settings()
    peer = request.client.host if request.client and request.client.host else None
    return resolve_client_ip(peer, request.headers.get("x-forwarded-for"), settings)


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
