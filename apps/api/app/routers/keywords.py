from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import Keyword
from app.schemas import (
    KeywordCreateRequest,
    KeywordListResponse,
    KeywordOut,
    KeywordUpdateRequest,
)

router = APIRouter(prefix="/keywords", tags=["keywords"])
operator = require_role("admin", "operator")


def _snapshot(keyword: Keyword) -> dict[str, Any]:
    return {
        "keyword": keyword.keyword,
        "language": keyword.language,
        "country_code": keyword.country_code,
        "category": keyword.category,
        "run_frequency": keyword.run_frequency,
        "priority": keyword.priority,
        "enabled": keyword.enabled,
        "notes": keyword.notes,
    }


def _get_keyword_or_404(db: Session, keyword_id: uuid.UUID) -> Keyword:
    keyword = db.get(Keyword, keyword_id)
    if keyword is None:
        raise AppError(404, "KEYWORD_NOT_FOUND", "关键词不存在")
    return keyword


def _ensure_unique(
    db: Session,
    *,
    keyword: str,
    language: str,
    country_code: str,
    exclude_id: uuid.UUID | None = None,
) -> None:
    stmt = select(Keyword.id).where(
        func.lower(Keyword.keyword) == keyword.strip().lower(),
        Keyword.language == language,
        Keyword.country_code == country_code,
    )
    if exclude_id is not None:
        stmt = stmt.where(Keyword.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise AppError(409, "KEYWORD_EXISTS", "同一语言和国家下已存在相同关键词")


@router.get("", summary="关键词列表")
def list_keywords(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    language: str | None = Query(default=None),
    country_code: str | None = Query(default=None),
    category: str | None = Query(default=None),
    run_frequency: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> KeywordListResponse:
    stmt = select(Keyword)
    count_stmt = select(func.count()).select_from(Keyword)
    conditions = []
    if language:
        conditions.append(Keyword.language == language.strip().lower())
    if country_code:
        conditions.append(Keyword.country_code == country_code.strip().upper())
    if category:
        conditions.append(Keyword.category == category.strip())
    if run_frequency:
        conditions.append(Keyword.run_frequency == run_frequency.strip())
    if enabled is not None:
        conditions.append(Keyword.enabled.is_(enabled))
    if q:
        conditions.append(Keyword.keyword.ilike(f"%{q.strip()}%"))
    for condition in conditions:
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(Keyword.priority.desc(), Keyword.created_at.asc(), Keyword.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return KeywordListResponse(
        items=[KeywordOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("", status_code=201, summary="新增关键词")
def create_keyword(
    payload: KeywordCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> KeywordOut:
    _ensure_unique(
        db,
        keyword=payload.keyword,
        language=payload.language,
        country_code=payload.country_code,
    )
    keyword = Keyword(
        keyword=payload.keyword,
        language=payload.language,
        country_code=payload.country_code,
        category=payload.category,
        run_frequency=payload.run_frequency,
        priority=payload.priority,
        enabled=payload.enabled,
        notes=payload.notes,
    )
    db.add(keyword)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "KEYWORD_EXISTS", "同一语言和国家下已存在相同关键词")
    record_audit(
        db,
        action="keyword.create",
        actor_id=auth.user.id,
        actor_label=auth.user.email,
        entity_type="keyword",
        entity_id=str(keyword.id),
        after=_snapshot(keyword),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(keyword)
    return KeywordOut.model_validate(keyword)


@router.patch("/{keyword_id}", summary="修改关键词")
def update_keyword(
    keyword_id: uuid.UUID,
    payload: KeywordUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> KeywordOut:
    keyword = _get_keyword_or_404(db, keyword_id)
    before = _snapshot(keyword)
    changes = payload.model_dump(exclude_unset=True)
    new_keyword = changes.get("keyword", keyword.keyword)
    new_language = changes.get("language", keyword.language)
    new_country = changes.get("country_code", keyword.country_code)
    if changes.get("keyword") is None and "keyword" in changes:
        raise AppError(422, "VALIDATION_ERROR", "关键词不能为空")
    if changes.get("language") is None and "language" in changes:
        raise AppError(422, "VALIDATION_ERROR", "语言不能为空")
    if changes.get("country_code") is None and "country_code" in changes:
        raise AppError(422, "VALIDATION_ERROR", "country_code 不能为空")
    _ensure_unique(
        db,
        keyword=new_keyword,
        language=new_language,
        country_code=new_country,
        exclude_id=keyword.id,
    )
    for field, value in changes.items():
        if field == "country_code":
            value = value.upper()
        elif field == "language":
            value = value.lower()
        setattr(keyword, field, value)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "KEYWORD_EXISTS", "同一语言和国家下已存在相同关键词")
    record_audit(
        db,
        action="keyword.update",
        actor_id=auth.user.id,
        actor_label=auth.user.email,
        entity_type="keyword",
        entity_id=str(keyword.id),
        before=before,
        after=_snapshot(keyword),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(keyword)
    return KeywordOut.model_validate(keyword)


@router.delete("/{keyword_id}", status_code=204, summary="删除关键词")
def delete_keyword(
    keyword_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
):
    keyword = _get_keyword_or_404(db, keyword_id)
    before = _snapshot(keyword)
    db.delete(keyword)
    record_audit(
        db,
        action="keyword.delete",
        actor_id=auth.user.id,
        actor_label=auth.user.email,
        entity_type="keyword",
        entity_id=str(keyword_id),
        before=before,
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    return None
