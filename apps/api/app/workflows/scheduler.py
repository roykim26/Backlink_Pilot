"""Default workflow scheduler: schedule definitions, due-slot calculation, idempotent execution.

All state is persisted in PostgreSQL (`workflow_executions`); no Redis is used.
Schedules are evaluated in APP_TIMEZONE. A missed slot is caught up only once and
only within a bounded window, so a long outage never floods historical cycles.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.discovery.service import recover_stale_search_reservations
from app.errors import AppError
from app.models import NotificationLog, WorkflowExecution
from app.workflows.service import (
    build_wf06_weekly_report,
    run_wf01_daily_discovery,
    run_wf02_enqueue_evaluations,
    run_wf03_notify_pending,
    run_wf04_followup_reminders,
    run_wf05_enqueue_due_link_checks,
    run_wf06_weekly_report_notify,
)

logger = logging.getLogger("backlinkpilot.workflows.scheduler")

MAX_ERROR_LENGTH = 2000
# A scheduled execution left in `running` beyond this lease is treated as a
# crashed attempt and safely retried for the same slot. Workflow actions are
# bounded DB operations (worker HTTP timeout is 180s), so 10 minutes is well
# above normal runtime while staying inside the smallest catch-up window (20m).
RUNNING_LEASE_TIMEOUT = timedelta(minutes=10)


@dataclass(frozen=True)
class WorkflowDefinition:
    id: str
    name: str
    description: str
    schedule_type: str  # daily | interval | weekly
    schedule_time: str | None = None
    weekday: int | None = None  # Monday=0
    interval_minutes: int | None = None
    catch_up_window_minutes: int = 1440

    @property
    def schedule_label(self) -> str:
        if self.schedule_type == "daily":
            return f"每日 {self.schedule_time}"
        if self.schedule_type == "interval":
            if self.interval_minutes == 60:
                return "每小时整点"
            return f"每 {self.interval_minutes} 分钟"
        weekday_label = "一二三四五六日"[self.weekday or 0]
        return f"每周{weekday_label} {self.schedule_time}"


WORKFLOW_DEFINITIONS: tuple[WorkflowDefinition, ...] = (
    WorkflowDefinition("wf01", "每日机会发现", "按启用关键词与频率创建发现任务（幂等）。", "daily", schedule_time="06:00", catch_up_window_minutes=1440),
    WorkflowDefinition("wf02", "待处理候选评估入队", "把待审核机会加入抓取与评分队列。", "interval", interval_minutes=10, catch_up_window_minutes=20),
    WorkflowDefinition("wf03", "待审核提醒", "站内汇总待审核机会（只提醒不批准）。", "daily", schedule_time="09:00", catch_up_window_minutes=1440),
    WorkflowDefinition("wf04", "申请跟进提醒", "对已提交且长时间无回复的申请生成站内提醒。", "daily", schedule_time="09:30", catch_up_window_minutes=1440),
    WorkflowDefinition("wf05", "到期外链验证入队", "把到期外链加入验证队列。", "interval", interval_minutes=60, catch_up_window_minutes=120),
    WorkflowDefinition("wf06", "每周运营报告", "生成并写入每周运营报告站内通知。", "weekly", schedule_time="08:00", weekday=0, catch_up_window_minutes=2880),
)
WORKFLOW_DEFINITIONS_BY_ID = {item.id: item for item in WORKFLOW_DEFINITIONS}

_ACTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "wf01": run_wf01_daily_discovery,
    "wf02": run_wf02_enqueue_evaluations,
    "wf03": run_wf03_notify_pending,
    "wf04": run_wf04_followup_reminders,
    "wf05": run_wf05_enqueue_due_link_checks,
    "wf06": run_wf06_weekly_report_notify,
}


def _tz(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001 - invalid tz falls back to UTC
        return ZoneInfo("UTC")


def get_workflow_definition(workflow_id: str) -> WorkflowDefinition:
    definition = WORKFLOW_DEFINITIONS_BY_ID.get(workflow_id)
    if definition is None:
        raise AppError(404, "WORKFLOW_NOT_FOUND", "工作流不存在")
    return definition


def _time_of(definition: WorkflowDefinition) -> time:
    return time.fromisoformat(definition.schedule_time or "00:00")


def latest_due_slot(definition: WorkflowDefinition, now: datetime, settings: Settings) -> datetime:
    """Return the latest scheduled slot (timezone-aware in APP_TIMEZONE) at or before `now`."""
    tz = _tz(settings)
    local_now = now.astimezone(tz)
    if definition.schedule_type == "interval":
        midnight = datetime.combine(local_now.date(), time.min, tzinfo=tz)
        elapsed = int((local_now - midnight).total_seconds())
        step = (definition.interval_minutes or 60) * 60
        bucket = elapsed // step
        return midnight + timedelta(seconds=bucket * step)
    at = _time_of(definition)
    if definition.schedule_type == "daily":
        candidate = datetime.combine(local_now.date(), at, tzinfo=tz)
        if candidate > local_now:
            candidate -= timedelta(days=1)
        return candidate
    weekday = definition.weekday or 0
    days_back = (local_now.weekday() - weekday) % 7
    candidate = datetime.combine(local_now.date() - timedelta(days=days_back), at, tzinfo=tz)
    if candidate > local_now:
        candidate -= timedelta(days=7)
    return candidate


def next_run_slot(definition: WorkflowDefinition, now: datetime, settings: Settings) -> datetime:
    """Return the next scheduled slot strictly after `now` (timezone-aware in APP_TIMEZONE)."""
    tz = _tz(settings)
    local_now = now.astimezone(tz)
    if definition.schedule_type == "interval":
        midnight = datetime.combine(local_now.date(), time.min, tzinfo=tz)
        elapsed = int((local_now - midnight).total_seconds())
        step = (definition.interval_minutes or 60) * 60
        next_bucket = (elapsed // step) + 1
        return midnight + timedelta(seconds=next_bucket * step)
    at = _time_of(definition)
    if definition.schedule_type == "daily":
        candidate = datetime.combine(local_now.date(), at, tzinfo=tz)
        if candidate <= local_now:
            candidate += timedelta(days=1)
        return candidate
    weekday = definition.weekday or 0
    days_ahead = (weekday - local_now.weekday()) % 7
    candidate = datetime.combine(local_now.date() + timedelta(days=days_ahead), at, tzinfo=tz)
    if candidate <= local_now:
        candidate += timedelta(days=7)
    return candidate


def slot_key(definition: WorkflowDefinition, slot_local: datetime) -> str:
    if definition.schedule_type == "weekly":
        iso = slot_local.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if definition.schedule_type == "interval":
        return slot_local.strftime("%Y-%m-%dT%H:%M")
    return slot_local.date().isoformat()


def idempotency_key_for(definition: WorkflowDefinition, slot_local: datetime) -> str:
    return f"{definition.id}:{slot_key(definition, slot_local)}"


def _summarize_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"value": str(result)[:500]}
    summary: dict[str, Any] = {}
    for key, value in result.items():
        if key == "report":
            continue
        if isinstance(value, list):
            summary[f"{key}_count"] = len(value)
        elif isinstance(value, dict):
            summary[key] = value
        else:
            if isinstance(value, str) and len(value) > 500:
                value = value[:500]
            summary[key] = value
    return summary


def _create_failure_notification(db: Session, definition: WorkflowDefinition, execution: WorkflowExecution) -> None:
    try:
        exists = db.scalar(
            select(NotificationLog.id).where(
                NotificationLog.event_type == "workflow_failed",
                NotificationLog.payload_summary["idempotency_key"].astext == execution.idempotency_key,
            )
        )
        if exists is not None:
            return
        db.add(
            NotificationLog(
                channel="in_app",
                target=None,
                event_type="workflow_failed",
                payload_summary={
                    "workflow_id": definition.id,
                    "workflow_name": definition.name,
                    "execution_id": str(execution.id),
                    "idempotency_key": execution.idempotency_key,
                    "scheduled_for": execution.scheduled_for.isoformat(),
                    "error": (execution.error or "unknown error")[:500],
                    "message": f"工作流 {definition.id}（{definition.name}）执行失败，请在工作流页面查看并人工补跑。",
                },
                status="recorded",
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 - failure alerting must not mask the original failure
        db.rollback()
        logger.exception("failed to record workflow failure notification")


def _running_lease_expired(execution: WorkflowExecution, now: datetime) -> bool:
    if execution.status != "running":
        return False
    started_at = execution.started_at
    if started_at is None:
        return True
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    return now - started_at >= RUNNING_LEASE_TIMEOUT


def execute_workflow(
    db: Session,
    settings: Settings,
    workflow_id: str,
    *,
    trigger: str = "scheduled",
    now: datetime | None = None,
    triggered_by: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Run one workflow with an execution record and idempotent scheduled-cycle semantics.

    - scheduled: computes the latest due slot in APP_TIMEZONE, skips if outside the
      catch-up window or if that slot is already running/succeeded, reuses a failed row
      for retry.
    - manual: always creates a new execution with a unique idempotency key.
    Exceptions are recorded as failed and re-raised.
    """
    definition = get_workflow_definition(workflow_id)
    tz = _tz(settings)
    current_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    try:
        recovered = recover_stale_search_reservations(db, settings, now=current_utc)
        if recovered["recovered_count"]:
            logger.warning(
                "recovered %s stale search reservations: %s",
                recovered["recovered_count"],
                ", ".join(recovered["usage_ids"]),
            )
    except Exception:  # noqa: BLE001 - maintenance must not block workflows
        db.rollback()
        logger.exception("failed to recover stale search reservations")

    if trigger == "scheduled":
        slot_local = latest_due_slot(definition, current_utc, settings)
        scheduled_for = slot_local.astimezone(timezone.utc)
        window = timedelta(minutes=definition.catch_up_window_minutes)
        if current_utc - scheduled_for > window:
            return {
                "workflow": workflow_id,
                "executed": False,
                "skipped": True,
                "reason": "STALE_CYCLE",
                "scheduled_for": scheduled_for.isoformat(),
                "latest_slot": scheduled_for.isoformat(),
            }
        idem_key = idempotency_key_for(definition, slot_local)
        existing = db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == idem_key).with_for_update())
        if existing is not None and existing.status == "success":
            db.commit()
            return {
                "workflow": workflow_id,
                "executed": False,
                "skipped": True,
                "reason": "ALREADY_EXECUTED",
                "execution_id": str(existing.id),
                "status": existing.status,
                "scheduled_for": existing.scheduled_for.isoformat(),
            }
        if existing is not None and existing.status == "running":
            if not _running_lease_expired(existing, current_utc):
                db.commit()
                return {
                    "workflow": workflow_id,
                    "executed": False,
                    "skipped": True,
                    "reason": "ALREADY_EXECUTED",
                    "execution_id": str(existing.id),
                    "status": existing.status,
                    "scheduled_for": existing.scheduled_for.isoformat(),
                }
            logger.warning(
                "recovering stale running workflow execution %s for %s (started_at=%s)",
                existing.id,
                workflow_id,
                existing.started_at,
            )
        if existing is not None:
            execution = existing
            execution.status = "running"
            execution.trigger = trigger
            execution.started_at = current_utc
            execution.finished_at = None
            execution.error = None
            execution.result_summary = {}
            db.add(execution)
            db.commit()
            db.refresh(execution)
        else:
            execution = WorkflowExecution(
                workflow_id=workflow_id,
                trigger=trigger,
                scheduled_for=scheduled_for,
                timezone=settings.app_timezone,
                status="running",
                idempotency_key=idem_key,
                started_at=current_utc,
                result_summary={},
            )
            db.add(execution)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                existing = db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == idem_key))
                if existing is not None and existing.status in {"success", "running"}:
                    return {
                        "workflow": workflow_id,
                        "executed": False,
                        "skipped": True,
                        "reason": "ALREADY_EXECUTED",
                        "execution_id": str(existing.id),
                        "status": existing.status,
                        "scheduled_for": existing.scheduled_for.isoformat(),
                    }
                raise
            db.refresh(execution)
    else:
        scheduled_for = current_utc
        execution = WorkflowExecution(
            workflow_id=workflow_id,
            trigger="manual",
            scheduled_for=scheduled_for,
            timezone=settings.app_timezone,
            status="running",
            idempotency_key=f"{workflow_id}:manual:{uuid.uuid4()}",
            started_at=current_utc,
            result_summary={},
            triggered_by=triggered_by,
        )
        db.add(execution)
        db.commit()
        db.refresh(execution)

    execution_id = execution.id
    # A scheduled cycle runs as-of its planned slot so catch-up uses the missed day/week.
    action_now = scheduled_for if trigger == "scheduled" else current_utc
    try:
        result = _ACTIONS[workflow_id](db, settings, now=action_now)
        summary = _summarize_result(result)
        finished = datetime.now(timezone.utc)
        execution = db.get(WorkflowExecution, execution_id)
        if execution is None:
            raise RuntimeError("workflow execution row disappeared")
        execution.status = "success"
        execution.finished_at = finished
        execution.result_summary = summary
        execution.error = None
        db.add(execution)
        db.commit()
        db.refresh(execution)
    except Exception as exc:  # noqa: BLE001 - record failure then re-raise
        db.rollback()
        execution = db.get(WorkflowExecution, execution_id)
        if execution is not None:
            execution.status = "failed"
            execution.finished_at = datetime.now(timezone.utc)
            execution.error = str(exc)[:MAX_ERROR_LENGTH]
            db.add(execution)
            db.commit()
            _create_failure_notification(db, definition, execution)
        raise

    return {
        "workflow": workflow_id,
        "executed": True,
        "skipped": False,
        "trigger": trigger,
        "execution_id": str(execution.id),
        "status": execution.status,
        "scheduled_for": execution.scheduled_for.isoformat(),
        "started_at": execution.started_at.isoformat(),
        "finished_at": execution.finished_at.isoformat() if execution.finished_at else None,
        "result_summary": summary,
    }


def workflow_status(db: Session, settings: Settings, *, now: datetime | None = None, recent_limit: int = 20) -> dict[str, Any]:
    current_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    items: list[dict[str, Any]] = []
    for definition in WORKFLOW_DEFINITIONS:
        latest = db.scalar(
            select(WorkflowExecution)
            .where(WorkflowExecution.workflow_id == definition.id)
            .order_by(WorkflowExecution.started_at.desc(), WorkflowExecution.created_at.desc())
            .limit(1)
        )
        last_success = db.scalar(
            select(WorkflowExecution)
            .where(WorkflowExecution.workflow_id == definition.id, WorkflowExecution.status == "success")
            .order_by(WorkflowExecution.started_at.desc())
            .limit(1)
        )
        items.append(
            {
                "workflow_id": definition.id,
                "name": definition.name,
                "description": definition.description,
                "schedule_type": definition.schedule_type,
                "schedule_label": definition.schedule_label,
                "catch_up_window_minutes": definition.catch_up_window_minutes,
                "next_run_at": next_run_slot(definition, current_utc, settings).astimezone(timezone.utc),
                "last_execution": latest,
                "last_success_at": last_success.finished_at if last_success else None,
            }
        )
    recent = db.scalars(
        select(WorkflowExecution).order_by(WorkflowExecution.started_at.desc(), WorkflowExecution.created_at.desc()).limit(recent_limit)
    ).all()
    return {
        "timezone": settings.app_timezone,
        "generated_at": current_utc,
        "items": items,
        "recent_executions": list(recent),
    }
