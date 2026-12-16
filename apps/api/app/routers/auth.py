from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, utcnow
from app.errors import AppError
from app.login_limits import (
    check_login_blocks,
    clear_email_limits,
    clear_login_limits,
    cleanup_expired_limits,
    register_login_failure,
)
from app.models import User, UserSession
from app.schemas import ChangePasswordRequest, LoginRequest, MeResponse, SessionInfo, UserOut
from app.security import (
    constant_time_equals,
    dummy_password_hash,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

INVALID_CREDENTIALS_MESSAGE = "邮箱或密码错误"
AUTH_LOCKED_MESSAGE = "登录失败次数过多，账号已临时锁定，请稍后再试"
RATE_LIMITED_MESSAGE = "登录尝试过于频繁，请稍后再试"


def _set_session_cookies(response: Response, token: str, csrf_token: str, settings: Settings) -> None:
    max_age = int(settings.session_ttl_hours * 3600)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )

def _clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name, path="/", secure=settings.cookie_secure,
        httponly=True, samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name, path="/", secure=settings.cookie_secure,
        httponly=False, samesite=settings.cookie_samesite,
    )

def _create_session(db: Session, user: User, request: Request, settings: Settings):
    now = utcnow()
    token = generate_session_token()
    csrf_token = generate_csrf_token()
    user_agent = request.headers.get("user-agent")
    session = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_secret=hash_token(csrf_token),
        ip_address=client_ip(request, settings),
        user_agent=user_agent[:512] if user_agent else None,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    return session, token, csrf_token

def _revoke_user_sessions(db: Session, user_id, now) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def _failed_attempt(
    db: Session,
    *,
    user: User | None,
    email: str,
    ip: str,
    rid: str | None,
    now,
    settings: Settings,
    reason: str,
) -> AppError:
    outcome = register_login_failure(db, ip, email, now, settings)
    if user is not None:
        user.failed_login_count = outcome.pair_failures
    record_audit(
        db,
        action="login_failed",
        actor_id=user.id if user is not None else None,
        actor_label=email,
        entity_type="user",
        entity_id=str(user.id) if user is not None else None,
        after={
            "reason": reason,
            "failed_attempts": outcome.pair_failures,
            "account_window_failures": outcome.account_failures,
        },
        ip_address=ip,
        request_id=rid,
    )
    # 单 IP+账号的 pair_locked 只由 login_rate_limits 的 ip_account 记录拦截，
    # 不写全局 user.locked_until，避免单个 IP 用 5 次错误密码锁死管理员账号。
    locked = outcome.pair_locked or outcome.account_locked
    if locked:
        if outcome.account_locked and user is not None:
            scopes = ["account"]
            if outcome.pair_locked:
                scopes.append("ip_account")
            user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            record_audit(
                db,
                action="account_locked",
                actor_id=user.id,
                actor_label=email,
                entity_type="user",
                entity_id=str(user.id),
                after={
                    "locked_until": user.locked_until.isoformat(),
                    "failed_attempts": user.failed_login_count,
                    "scopes": scopes,
                },
                ip_address=ip,
                request_id=rid,
            )
        db.commit()
        return AppError(429, "AUTH_LOCKED", AUTH_LOCKED_MESSAGE)
    db.commit()
    return AppError(401, "INVALID_CREDENTIALS", INVALID_CREDENTIALS_MESSAGE)


@router.post("/login", summary="邮箱密码登录")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> MeResponse:
    now = utcnow()
    email = payload.email.strip().lower()
    ip = client_ip(request, settings) or "unknown"
    rid = request_id_of(request)
    cleanup_expired_limits(db, now)
    user = db.scalar(select(User).where(User.email == email))

    if user is not None and user.locked_until is not None and user.locked_until <= now:
        user.locked_until = None
        user.failed_login_count = 0
        clear_email_limits(db, email)

    block = check_login_blocks(db, ip, email, now, settings)
    if block is None and user is not None and user.locked_until is not None and user.locked_until > now:
        block = "account"
    if block is not None:
        reason = "ip_rate_limited" if block == "ip" else "account_locked"
        record_audit(
            db,
            action="login_failed",
            actor_id=user.id if user is not None else None,
            actor_label=email,
            entity_type="user",
            entity_id=str(user.id) if user is not None else None,
            after={"reason": reason, "scope": block},
            ip_address=ip,
            request_id=rid,
        )
        db.commit()
        if block == "ip":
            raise AppError(429, "RATE_LIMITED", RATE_LIMITED_MESSAGE)
        raise AppError(429, "AUTH_LOCKED", AUTH_LOCKED_MESSAGE)

    if user is None:
        verify_password(payload.password, dummy_password_hash())
        raise _failed_attempt(
            db,
            user=None,
            email=email,
            ip=ip,
            rid=rid,
            now=now,
            settings=settings,
            reason="unknown_email",
        )

    if not user.is_active:
        verify_password(payload.password, user.password_hash)
        raise _failed_attempt(
            db,
            user=user,
            email=email,
            ip=ip,
            rid=rid,
            now=now,
            settings=settings,
            reason="inactive",
        )

    if not verify_password(payload.password, user.password_hash):
        raise _failed_attempt(
            db,
            user=user,
            email=email,
            ip=ip,
            rid=rid,
            now=now,
            settings=settings,
            reason="bad_password",
        )

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    clear_login_limits(db, ip, email)
    session, token, csrf_token = _create_session(db, user, request, settings)
    audit_entry = record_audit(db, action="login_success", actor_id=user.id, actor_label=user.email, entity_type="user", entity_id=str(user.id), after={"session_id": str(session.id), "role": user.role}, ip_address=ip, request_id=rid)
    db.add(session)

    db.commit()
    _set_session_cookies(response, token, csrf_token, settings)
    return MeResponse(
        user=UserOut.model_validate(user),
        csrf_token=csrf_token,
        session=SessionInfo(expires_at=session.expires_at, idle_timeout_minutes=settings.session_idle_timeout_minutes),
    )

@router.post("/logout", summary="退出登录")
def logout(request: Request, response: Response, auth: AuthContext = Depends(require_csrf), db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict:
    now = utcnow()
    auth.session.revoked_at = now
    record_audit(db, action="logout", actor_id=auth.user.id, actor_label=auth.user.email, entity_type="user", entity_id=str(auth.user.id), after={"session_id": str(auth.session.id)}, ip_address=client_ip(request, settings), request_id=request_id_of(request))
    db.commit()
    _clear_session_cookies(response, settings)
    return {"status": "ok"}

@router.get("/me", summary="当前登录用户")
def me(request: Request, auth: AuthContext = Depends(get_current_auth), settings: Settings = Depends(get_settings)) -> MeResponse:
    cookie = request.cookies.get(settings.csrf_cookie_name)
    csrf_token = cookie if cookie and constant_time_equals(hash_token(cookie), auth.session.csrf_secret) else None
    return MeResponse(
        user=UserOut.model_validate(auth.user),
        csrf_token=csrf_token,
        session=SessionInfo(expires_at=auth.session.expires_at, idle_timeout_minutes=settings.session_idle_timeout_minutes),
    )

@router.post("/change-password", summary="修改本人密码并轮换会话")
def change_password(payload: ChangePasswordRequest, request: Request, response: Response, auth: AuthContext = Depends(require_csrf), db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> MeResponse:
    if not verify_password(payload.current_password, auth.user.password_hash):
        raise AppError(400, "INVALID_CURRENT_PASSWORD", "当前密码不正确")
    if verify_password(payload.new_password, auth.user.password_hash):
        raise AppError(400, "PASSWORD_REUSED", "新密码不能与当前密码相同")
    errors = validate_password_strength(payload.new_password)
    if errors:
        raise AppError(400, "WEAK_PASSWORD", "新密码不符合安全要求", {"errors": errors})
    now = utcnow()
    auth.user.password_hash = hash_password(payload.new_password)
    auth.user.must_change_password = False
    _revoke_user_sessions(db, auth.user.id, now)
    session, token, csrf_token = _create_session(db, auth.user, request, settings)
    db.add(session)
    record_audit(db, action="password_changed", actor_id=auth.user.id, actor_label=auth.user.email, entity_type="user", entity_id=str(auth.user.id), after={"sessions_revoked": True, "new_session_id": str(session.id)}, ip_address=client_ip(request, settings), request_id=request_id_of(request))
    db.commit()
    _set_session_cookies(response, token, csrf_token, settings)
    return MeResponse(
        user=UserOut.model_validate(auth.user),
        csrf_token=csrf_token,
        session=SessionInfo(expires_at=session.expires_at, idle_timeout_minutes=settings.session_idle_timeout_minutes),
    )
