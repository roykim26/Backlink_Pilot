from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.discovery.providers.base import ProviderError
from app.analysis.service import evaluate_opportunity
from app.discovery.service import execute_discovery_run
from app.errors import AppError
from app.models import DiscoveryRun
from app.schemas import (
    InternalCheckLinkResponse,
    InternalEvaluateResponse,
    InternalExecuteResponse,
    OpportunityEvaluateRequest,
)
from app.security import constant_time_equals
from app.verification.service import verify_backlink
from app.workflows.scheduler import execute_workflow
from app.workflows.service import (
    build_wf06_weekly_report,
    run_wf01_daily_discovery,
    run_wf02_enqueue_evaluations,
    run_wf03_notify_pending,
    run_wf04_followup_reminders,
    run_wf05_enqueue_due_link_checks,
    run_wf06_weekly_report_notify,
)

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


@router.post(
    "/opportunities/{opportunity_id}/evaluate",
    response_model=InternalEvaluateResponse,
    include_in_schema=False,
    dependencies=[Depends(verify_internal_token)],
    summary="内部接口：抓取并评估外链机会（仅 Worker 调用）",
)
async def evaluate_opportunity_internal(
    opportunity_id: uuid.UUID,
    payload: OpportunityEvaluateRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> InternalEvaluateResponse:
    outcome = await evaluate_opportunity(
        db,
        settings,
        opportunity_id,
        force_fetch=bool(payload.force_fetch) if payload else False,
    )
    return InternalEvaluateResponse(
        opportunity_id=opportunity_id,
        status=outcome.status,
        error_code=outcome.error_code,
        error_message=outcome.error_message,
        retryable=outcome.retryable,
        page_status=outcome.page_status,
        review_status=outcome.review_status,
        quality_score=outcome.quality_score,
        hard_block_reason=outcome.hard_block_reason,
        ai_status=outcome.ai_status,
    )


@router.post(
    "/backlinks/{backlink_id}/check",
    response_model=InternalCheckLinkResponse,
    include_in_schema=False,
    dependencies=[Depends(verify_internal_token)],
    summary="内部接口：执行单条外链验证（仅 Worker 调用）",
)
async def check_backlink_internal(
    backlink_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> InternalCheckLinkResponse:
    outcome = await verify_backlink(db, settings, backlink_id)
    return InternalCheckLinkResponse(
        backlink_id=outcome.backlink_id,
        check_id=outcome.check_id,
        status=outcome.status,
        link_status=outcome.link_status,
        indexability=outcome.indexability,
        error_code=outcome.error_code,
        error_message=outcome.error_message,
        retryable=outcome.retryable,
        notification_event=outcome.notification_event,
        risk_flags=outcome.risk_flags,
        notification_events=outcome.notification_events,
    )



@router.post(
    "/workflows/{workflow_id}/run-scheduled",
    include_in_schema=False,
    dependencies=[Depends(verify_internal_token)],
    summary="内部接口：按计划槽位执行单个工作流（包含执行记录与幂等，仅 Worker 调用）",
)
def run_workflow_scheduled(
    workflow_id: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return execute_workflow(db, settings, workflow_id, trigger="scheduled")


@router.post("/workflows/wf01/daily-discovery", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-01 每日机会发现")
def wf01_daily_discovery(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return run_wf01_daily_discovery(db, settings)


@router.post("/workflows/wf02/enqueue-evaluations", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-02 待处理候选抓取与评分入队")
def wf02_enqueue_evaluations(
    limit: int = 50,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return run_wf02_enqueue_evaluations(db, settings, limit=limit)


@router.post("/workflows/wf03/notify-pending", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-03 待审核提醒（只提醒不批准）")
def wf03_notify_pending(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return run_wf03_notify_pending(db, settings)


@router.post("/workflows/wf04/followup-reminders", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-04 提交跟进提醒（不自动发邮件）")
def wf04_followup_reminders(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return run_wf04_followup_reminders(db, settings)


@router.post("/workflows/wf05/enqueue-due-link-checks", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-05 到期外链验证入队")
def wf05_enqueue_due_link_checks(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return run_wf05_enqueue_due_link_checks(db, settings)


@router.get("/workflows/wf06/weekly-report", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-06 每周运营报告（实时查询）")
def wf06_weekly_report(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return build_wf06_weekly_report(db, settings)


@router.post("/workflows/wf06/weekly-report/notify", include_in_schema=False, dependencies=[Depends(verify_internal_token)], summary="内部接口：WF-06 每周运营报告站内通知")
def wf06_weekly_report_notify(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return run_wf06_weekly_report_notify(db, settings)
