from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.discovery.providers.base import ProviderError
from app.discovery.service import execute_discovery_run
from app.errors import AppError
from app.models import DiscoveryRun
from app.schemas import InternalExecuteResponse
from app.security import constant_time_equals

router = APIRouter(prefix="/internal", tags=["internal"])


def verify_internal_token(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    provided = request.headers.get("x-internal-token")
    if not provided or not constant_time_equals(provided, settings.internal_api_token):
        raise AppError(401, "INTERNAL_AUTH_FAILED", "内部接口鉴权失败")


@router.post(
    "/discovery-runs/{run_id}/execute",
    response_model=InternalExecuteResponse,
    include_in_schema=False,
    dependencies=[Depends(verify_internal_token)],
    summary="内部接口：执行发现任务（仅 Worker 调用）",
)
async def execute_discovery_run_internal(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> InternalExecuteResponse:
    try:
        run = await execute_discovery_run(db, settings, run_id)
    except ProviderError as exc:
        if exc.code == "RUN_NOT_FOUND":
            raise AppError(404, "DISCOVERY_RUN_NOT_FOUND", "发现任务不存在")
        raise
    metadata = run.run_metadata or {}
    errors = metadata.get("errors") if isinstance(metadata.get("errors"), list) else []
    first_error = errors[0] if errors and isinstance(errors[0], dict) else {}
    return InternalExecuteResponse(
        run_id=run.id,
        status=run.status,
        found_count=run.found_count,
        new_count=run.new_count,
        duplicate_count=run.duplicate_count,
        error_code=first_error.get("code") if run.status != "success" else None,
        error_message=run.error_message,
        retryable=bool(first_error.get("retryable")) if run.status != "success" else False,
    )
