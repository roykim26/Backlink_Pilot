from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings, get_settings
from app.db import get_db
from app.errors import AppError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


def _liveness(settings: Settings) -> dict:
    return {"status": "ok", "service": "backlinkpilot-api", "version": __version__, "env": settings.app_env}


@router.get("/health", summary="Liveness probe")
def health(settings: Settings = Depends(get_settings)) -> dict:
    return _liveness(settings)


@router.get("/health/ready", summary="Readiness probe (checks database)")
def readiness(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("readiness check failed: %s", exc.__class__.__name__)
        raise AppError(503, "NOT_READY", "服务暂未就绪：数据库连接不可用", {"database": "unavailable"}) from exc
    return {"status": "ready", "checks": {"database": "ok"}}

