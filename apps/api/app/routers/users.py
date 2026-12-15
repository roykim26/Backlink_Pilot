from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, request_id_of, require_csrf, require_role, utcnow
from app.errors import AppError
from app.models import User, UserSession
from app.schemas import (
    UserCreateRequest,
    UserCreateResponse,
    UserListResponse,
    UserOut,
    UserUpdateRequest,
)
from app.security import generate_temporary_password, hash_password, validate_password_strength

router = APIRouter(prefix="/users", tags=["users"])
admin_only = require_role("admin")


def _revoke_sessions(db: Session, user_id, now) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def _active_admin_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))) or 0)


def _snapshot(user: User) -> dict:
    return {
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
    }


def _get_user_or_404(db: Session, user_id) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(404, "USER_NOT_FOUND", "用户不存在")
    return user


@router.get("", summary="用户列表（管理员）")
def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(admin_only),
) -> UserListResponse:
    total = int(db.scalar(select(func.count()).select_from(User)) or 0)
    users = db.scalars(
        select(User).order_by(User.created_at.asc(), User.id.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return UserListResponse(items=[UserOut.model_validate(u) for u in users], page=page, page_size=page_size, total=total)


@router.get("/{user_id}", summary="用户详情（管理员）")
def get_user(user_id: uuid.UUID, db: Session = Depends(get_db), auth: AuthContext = Depends(admin_only)) -> UserOut:
    return UserOut.model_validate(_get_user_or_404(db, user_id))


@router.post("", status_code=201, summary="创建用户（管理员）")
def create_user(
    payload: UserCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _admin: AuthContext = Depends(admin_only),
) -> UserCreateResponse:
    email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise AppError(409, "USER_EMAIL_EXISTS", "该邮箱已存在")

    temporary_password = None
    must_change = payload.must_change_password
    if payload.password:
        errors = validate_password_strength(payload.password)
        if errors:
            raise AppError(400, "WEAK_PASSWORD", "密码不符合安全要求", {"errors": errors})
        password = payload.password
    else:
        password = generate_temporary_password()
        temporary_password = password
        must_change = True

    user = User(
        email=email,
        password_hash=hash_password(password),
        display_name=payload.display_name.strip(),
        role=payload.role,
        is_active=True,
        must_change_password=must_change,
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        action="user_created",
        actor_id=_admin.user.id,
        actor_label=_admin.user.email,
        entity_type="user",
        entity_id=str(user.id),
        after=_snapshot(user),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    return UserCreateResponse(user=UserOut.model_validate(user), temporary_password=temporary_password)


@router.patch("/{user_id}", summary="更新用户（管理员）")
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _admin: AuthContext = Depends(admin_only),
) -> UserOut:
    user = _get_user_or_404(db, user_id)
    data = payload.model_dump(exclude_unset=True)
    before = _snapshot(user)
    now = utcnow()
    changed: list[str] = []

    if "display_name" in data and data["display_name"] is not None:
        cleaned = data["display_name"].strip()
        if not cleaned:
            raise AppError(400, "VALIDATION_ERROR", "显示名称不能为空")
        if cleaned != user.display_name:
            user.display_name = cleaned
            changed.append("display_name")

    role_removed_admin = False
    could_be_last_admin = user.role == "admin" and user.is_active
    new_role = data.get("role")
    new_active = data.get("is_active")
    if (new_role is not None and new_role != "admin") or (new_active is False):
        role_removed_admin = True

    if could_be_last_admin and role_removed_admin and _active_admin_count(db) <= 1:
        raise AppError(409, "LAST_ADMIN", "系统至少需要保留一名启用中的管理员")

    if new_role is not None and new_role != user.role:
        user.role = new_role
        changed.append("role")

    if new_active is not None and new_active != user.is_active:
        user.is_active = new_active
        changed.append("is_active")
        if new_active is False:
            _revoke_sessions(db, user.id, now)

    if "password" in data and data["password"] is not None:
        errors = validate_password_strength(data["password"])
        if errors:
            raise AppError(400, "WEAK_PASSWORD", "密码不符合安全要求", {"errors": errors})
        user.password_hash = hash_password(data["password"])
        user.must_change_password = True
        user.failed_login_count = 0
        user.locked_until = None
        _revoke_sessions(db, user.id, now)
        changed.append("password")
    elif "must_change_password" in data and data["must_change_password"] is not None:
        if data["must_change_password"] != user.must_change_password:
            user.must_change_password = data["must_change_password"]
            changed.append("must_change_password")

    if not changed:
        return UserOut.model_validate(user)

    after = _snapshot(user)
    record_audit(
        db,
        action="user_updated",
        actor_id=_admin.user.id,
        actor_label=_admin.user.email,
        entity_type="user",
        entity_id=str(user.id),
        before=before,
        after={**after, "changed_fields": sorted(set(changed))},
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    return UserOut.model_validate(user)

