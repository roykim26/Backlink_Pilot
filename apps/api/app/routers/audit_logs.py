from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import AuthContext, require_role
from app.models import AuditLog
from app.schemas import AuditLogListResponse, AuditLogOut

router = APIRouter(prefix="/audit-logs", tags=["audit"])
admin_only = require_role("admin")


@router.get("", summary="审计日志列表（管理员，只读）")
def list_audit_logs(
    action: str | None = Query(default=None, max_length=100),
    entity_type: str | None = Query(default=None, max_length=100),
    actor_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(admin_only),
) -> AuditLogListResponse:
    conditions = []
    if action:
        conditions.append(AuditLog.action == action)
    if entity_type:
        conditions.append(AuditLog.entity_type == entity_type)
    if actor_id:
        conditions.append(AuditLog.actor_id == actor_id)

    count_stmt = select(func.count()).select_from(AuditLog)
    stmt = select(AuditLog)
    for cond in conditions:
        count_stmt = count_stmt.where(cond)
        stmt = stmt.where(cond)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return AuditLogListResponse(items=[AuditLogOut.model_validate(r) for r in rows], page=page, page_size=page_size, total=total)

