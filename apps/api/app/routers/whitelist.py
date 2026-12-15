from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import WhitelistDomain
from app.schemas import (
    WhitelistDomainCreateRequest,
    WhitelistDomainListResponse,
    WhitelistDomainOut,
    WhitelistDomainUpdateRequest,
)

router = APIRouter(prefix="/whitelist-domains", tags=["blacklist"])
operator = require_role("admin", "operator")


def _snapshot(entry: WhitelistDomain) -> dict[str, Any]:
    return {
        "domain": entry.domain,
        "reason_code": entry.reason_code,
        "reason_note": entry.reason_note,
        "expires_at": entry.expires_at.isoformat() if entry.expires_at else None,
    }


def _get_or_404(db: Session, entry_id: uuid.UUID) -> WhitelistDomain:
    entry = db.get(WhitelistDomain, entry_id)
    if entry is None:
        raise AppError(404, "WHITELIST_ENTRY_NOT_FOUND", "白名单记录不存在")
    return entry


@router.get("", response_model=WhitelistDomainListResponse, summary="白名单域名列表")
def list_blacklist_domains(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> WhitelistDomainListResponse:
    stmt = select(WhitelistDomain)
    count_stmt = select(func.count()).select_from(WhitelistDomain)
    if q:
        condition = WhitelistDomain.domain.ilike(f"%{q.strip()}%")
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(WhitelistDomain.created_at.desc(), WhitelistDomain.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return WhitelistDomainListResponse(
        items=[WhitelistDomainOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("", status_code=201, response_model=WhitelistDomainOut, summary="新增白名单域名")
def create_blacklist_domain(
    payload: WhitelistDomainCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> WhitelistDomainOut:
    existing = db.scalar(select(WhitelistDomain).where(WhitelistDomain.domain == payload.domain))
    if existing is not None:
        raise AppError(409, "WHITELIST_DOMAIN_EXISTS", "该域名已在白名单中")
    entry = WhitelistDomain(
        domain=payload.domain,
        reason_code=payload.reason_code,
        reason_note=payload.reason_note,
        created_by=_operator.user.id,
        expires_at=payload.expires_at,
    )
    db.add(entry)
    db.flush()
    record_audit(
        db,
        action="whitelist.domain_added",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="blacklist_domain",
        entity_id=str(entry.id),
        after=_snapshot(entry),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(entry)
    return WhitelistDomainOut.model_validate(entry)


@router.patch("/{entry_id}", response_model=WhitelistDomainOut, summary="更新白名单域名")
def update_blacklist_domain(
    entry_id: uuid.UUID,
    payload: WhitelistDomainUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> WhitelistDomainOut:
    entry = _get_or_404(db, entry_id)
    before = _snapshot(entry)
    if payload.reason_code is not None:
        entry.reason_code = payload.reason_code
    if payload.reason_note is not None:
        entry.reason_note = payload.reason_note
    if payload.expires_at is not None:
        entry.expires_at = payload.expires_at
    record_audit(
        db,
        action="whitelist.domain_updated",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="blacklist_domain",
        entity_id=str(entry.id),
        before=before,
        after=_snapshot(entry),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(entry)
    return WhitelistDomainOut.model_validate(entry)


@router.delete("/{entry_id}", summary="移除白名单域名")
def delete_blacklist_domain(
    entry_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> dict[str, Any]:
    entry = _get_or_404(db, entry_id)
    before = _snapshot(entry)
    record_audit(
        db,
        action="whitelist.domain_removed",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="blacklist_domain",
        entity_id=str(entry.id),
        before=before,
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.delete(entry)
    db.commit()
    return {"removed": True, "id": str(entry_id)}