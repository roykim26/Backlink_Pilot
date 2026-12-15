from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import AuthContext, get_current_auth
from app.models import NotificationLog
from app.schemas import NotificationListResponse, NotificationOut

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse, summary="站内通知与提醒记录")
def list_notifications(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    event_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> NotificationListResponse:
    stmt = select(NotificationLog)
    count_stmt = select(func.count()).select_from(NotificationLog)
    if event_type:
        stmt = stmt.where(NotificationLog.event_type == event_type.strip())
        count_stmt = count_stmt.where(NotificationLog.event_type == event_type.strip())
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return NotificationListResponse(
        items=[NotificationOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )
