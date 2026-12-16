from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import WorkflowExecution
from app.schemas import (
    WorkflowExecutionOut,
    WorkflowListResponse,
    WorkflowRunResponse,
    WorkflowStatusOut,
)
from app.workflows.scheduler import execute_workflow, workflow_status

router = APIRouter(prefix="/workflows", tags=["workflows"])
operator = require_role("admin", "operator")


@router.get("", response_model=WorkflowListResponse, summary="工作流调度状态与最近执行记录")
def list_workflows(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _auth: AuthContext = Depends(get_current_auth),
) -> WorkflowListResponse:
    status = workflow_status(db, settings)
    items = [
        WorkflowStatusOut(
            workflow_id=item["workflow_id"],
            name=item["name"],
            description=item["description"],
            schedule_type=item["schedule_type"],
            schedule_label=item["schedule_label"],
            catch_up_window_minutes=item["catch_up_window_minutes"],
            next_run_at=item["next_run_at"],
            last_execution=WorkflowExecutionOut.model_validate(item["last_execution"]) if item["last_execution"] else None,
            last_success_at=item["last_success_at"],
        )
        for item in status["items"]
    ]
    return WorkflowListResponse(
        timezone=status["timezone"],
        generated_at=status["generated_at"],
        items=items,
        recent_executions=[WorkflowExecutionOut.model_validate(row) for row in status["recent_executions"]],
    )


@router.post("/{workflow_id}/run", response_model=WorkflowRunResponse, summary="人工补跑工作流")
def run_workflow_manually(
    workflow_id: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> WorkflowRunResponse:
    try:
        outcome = execute_workflow(db, settings, workflow_id, trigger="manual", triggered_by=auth.user.id)
    except AppError as exc:
        db.rollback()
        record_audit(
            db,
            action="workflow.manual_run",
            actor_id=auth.user.id,
            actor_label=auth.user.email,
            entity_type="workflow",
            entity_id=workflow_id,
            after={
                "workflow_id": workflow_id,
                "trigger": "manual",
                "status": "failed",
                "error_code": exc.code,
                "error": exc.message[:500],
            },
            ip_address=client_ip(request, settings),
            request_id=request_id_of(request),
        )
        db.commit()
        raise
    except Exception as exc:  # noqa: BLE001 - execution row already records failure
        record_audit(
            db,
            action="workflow.manual_run",
            actor_id=auth.user.id,
            actor_label=auth.user.email,
            entity_type="workflow",
            entity_id=workflow_id,
            after={"workflow_id": workflow_id, "trigger": "manual", "status": "failed", "error": str(exc)[:500]},
            ip_address=client_ip(request, settings),
            request_id=request_id_of(request),
        )
        db.commit()
        raise AppError(500, "WORKFLOW_EXECUTION_FAILED", "工作流执行失败，请查看执行记录与日志") from exc

    execution = db.get(WorkflowExecution, uuid.UUID(outcome["execution_id"]))
    if execution is None:
        raise AppError(500, "WORKFLOW_EXECUTION_FAILED", "工作流执行记录不存在")
    record_audit(
        db,
        action="workflow.manual_run",
        actor_id=auth.user.id,
        actor_label=auth.user.email,
        entity_type="workflow",
        entity_id=workflow_id,
        after={
            "workflow_id": workflow_id,
            "trigger": "manual",
            "status": execution.status,
            "execution_id": str(execution.id),
            "result_summary": outcome.get("result_summary") or {},
        },
        ip_address=client_ip(request, settings),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(execution)
    return WorkflowRunResponse(
        execution=WorkflowExecutionOut.model_validate(execution),
        result=outcome.get("result_summary") or {},
    )
