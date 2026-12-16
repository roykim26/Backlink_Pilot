from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.audit import AuditLog
from app.config import get_settings
from app.models import Job, Keyword, NotificationLog, Opportunity, WorkflowExecution
from app.workflows import scheduler
from app.workflows.scheduler import (
    RUNNING_LEASE_TIMEOUT,
    WORKFLOW_DEFINITIONS,
    WORKFLOW_DEFINITIONS_BY_ID,
    execute_workflow,
    idempotency_key_for,
    latest_due_slot,
    next_run_slot,
    slot_key,
)
from tests.conftest import login, make_user

PASSWORD = "StrongPass!2026"
INTERNAL_HEADERS = {"X-Internal-Token": os.environ["INTERNAL_API_TOKEN"]}


def _login_role(client, db, role, email=None):
    email = email or f"{role}@example.com"
    make_user(db, email=email, password=PASSWORD, role=role)
    r, headers = login(client, email, PASSWORD)
    assert r.status_code == 200, r.text
    return headers


def _local(year, month, day, hour, minute=0, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=ZoneInfo(get_settings().app_timezone))


def test_slots_respect_app_timezone_daily_weekly_interval():
    settings = get_settings()
    assert settings.app_timezone in {"Asia/Tokyo", "Asia/Shanghai"}
    wf01 = WORKFLOW_DEFINITIONS_BY_ID["wf01"]
    before = _local(2026, 12, 15, 5, 59).astimezone(timezone.utc)
    assert latest_due_slot(wf01, before, settings).date().isoformat() == "2026-12-14"
    assert next_run_slot(wf01, before, settings).date().isoformat() == "2026-12-15"
    after = _local(2026, 12, 15, 6, 0).astimezone(timezone.utc)
    assert latest_due_slot(wf01, after, settings).date().isoformat() == "2026-12-15"
    assert next_run_slot(wf01, after, settings).date().isoformat() == "2026-12-16"

    wf06 = WORKFLOW_DEFINITIONS_BY_ID["wf06"]
    sunday = _local(2026, 12, 13, 23, 0).astimezone(timezone.utc)
    assert latest_due_slot(wf06, sunday, settings).date().isoformat() == "2026-12-07"
    assert next_run_slot(wf06, sunday, settings).date().isoformat() == "2026-12-14"
    monday_after = _local(2026, 12, 14, 9, 0).astimezone(timezone.utc)
    assert latest_due_slot(wf06, monday_after, settings).date().isoformat() == "2026-12-14"
    assert slot_key(wf06, latest_due_slot(wf06, monday_after, settings)) == "2026-W51"

    wf02 = WORKFLOW_DEFINITIONS_BY_ID["wf02"]
    t = _local(2026, 12, 15, 10, 17, 45).astimezone(timezone.utc)
    assert latest_due_slot(wf02, t, settings).strftime("%H:%M") == "10:10"
    assert next_run_slot(wf02, t, settings).strftime("%H:%M") == "10:20"
    assert slot_key(wf02, latest_due_slot(wf02, t, settings)) == "2026-12-15T10:10"
    assert idempotency_key_for(wf02, latest_due_slot(wf02, t, settings)) == "wf02:2026-12-15T10:10"


def test_scheduled_execution_idempotency_and_catchup_window(db):
    settings = get_settings()
    t = _local(2026, 12, 15, 10, 12).astimezone(timezone.utc)
    first = execute_workflow(db, settings, "wf02", trigger="scheduled", now=t)
    assert first["executed"] is True and first["status"] == "success"
    second = execute_workflow(db, settings, "wf02", trigger="scheduled", now=t)
    assert second["executed"] is False and second["reason"] == "ALREADY_EXECUTED"
    assert second["execution_id"] == first["execution_id"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(WorkflowExecution).where(WorkflowExecution.workflow_id == "wf02")) == 1

    # 故意把周一 08:00 的槽位放到周三 09:00：超出 2880 分钟补跑窗口，不再补跑
    stale_time = _local(2026, 12, 16, 10, 0).astimezone(timezone.utc)
    stale = execute_workflow(db, settings, "wf06", trigger="scheduled", now=stale_time)
    assert stale["executed"] is False and stale["reason"] == "STALE_CYCLE"
    assert stale["scheduled_for"].startswith("2026-12-14T")
    assert db.scalar(select(func.count()).select_from(WorkflowExecution).where(WorkflowExecution.workflow_id == "wf06")) == 0


def test_all_workflows_execute_once_per_slot(db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "seed_enabled", False)
    monkeypatch.setattr(settings, "rss_enabled", False)
    monkeypatch.setattr(settings, "search_provider", "none")
    db.add(Keyword(keyword="大学 リンク集", language="ja", country_code="JP", priority=5, enabled=True, run_frequency="daily"))
    db.commit()
    now = _local(2026, 12, 15, 10, 12).astimezone(timezone.utc)
    for definition in WORKFLOW_DEFINITIONS:
        first = execute_workflow(db, settings, definition.id, trigger="scheduled", now=now)
        assert first["executed"] is True and first["status"] == "success", (definition.id, first)
        second = execute_workflow(db, settings, definition.id, trigger="scheduled", now=now)
        assert second["executed"] is False and second["reason"] == "ALREADY_EXECUTED", (definition.id, second)
    db.expire_all()
    rows = db.scalars(select(WorkflowExecution).order_by(WorkflowExecution.workflow_id)).all()
    assert len(rows) == 6
    assert all(row.status == "success" and row.trigger == "scheduled" for row in rows)
    assert all(isinstance(row.result_summary, dict) for row in rows)
    assert all(row.workflow_id in WORKFLOW_DEFINITIONS_BY_ID for row in rows)


def test_failed_execution_is_recorded_notified_and_retried_same_slot(db, monkeypatch):
    settings = get_settings()
    now = _local(2026, 12, 15, 9, 5).astimezone(timezone.utc)
    key = "wf03:2026-12-15"

    def boom(db_session, settings_arg, *, now=None):
        raise RuntimeError("simulated workflow failure")

    monkeypatch.setitem(scheduler._ACTIONS, "wf03", boom)
    with pytest.raises(RuntimeError, match="simulated workflow failure"):
        execute_workflow(db, settings, "wf03", trigger="scheduled", now=now)
    db.expire_all()
    failed = db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == key))
    assert failed is not None and failed.status == "failed" and failed.finished_at is not None
    assert "simulated workflow failure" in failed.error
    notif = db.scalar(select(NotificationLog).where(NotificationLog.event_type == "workflow_failed"))
    assert notif is not None and notif.payload_summary["idempotency_key"] == key
    assert notif.payload_summary["workflow_id"] == "wf03"
    assert len(db.scalars(select(NotificationLog).where(NotificationLog.event_type == "workflow_failed")).all()) == 1

    # 同一槽位恢复后重跑：复用 failed 记录，不重复建行/通知
    monkeypatch.setitem(scheduler._ACTIONS, "wf03", lambda db_session, settings_arg, *, now=None: {"workflow": "wf03", "created": True})
    retried = execute_workflow(db, settings, "wf03", trigger="scheduled", now=now)
    assert retried["executed"] is True and retried["execution_id"] == str(failed.id)
    db.expire_all()
    row = db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == key))
    assert row is not None and row.status == "success" and row.error is None
    assert db.scalar(select(func.count()).select_from(WorkflowExecution).where(WorkflowExecution.workflow_id == "wf03")) == 1
    assert db.scalar(select(func.count()).select_from(NotificationLog).where(NotificationLog.event_type == "workflow_failed")) == 1


def test_stale_running_execution_is_recovered_and_retried_same_slot(db, monkeypatch):
    settings = get_settings()
    now = _local(2026, 12, 15, 10, 12).astimezone(timezone.utc)
    definition = WORKFLOW_DEFINITIONS_BY_ID["wf02"]
    slot = latest_due_slot(definition, now, settings)
    key = idempotency_key_for(definition, slot)
    stale_started = now - RUNNING_LEASE_TIMEOUT - timedelta(seconds=1)
    stale = WorkflowExecution(
        workflow_id="wf02",
        trigger="scheduled",
        scheduled_for=slot.astimezone(timezone.utc),
        timezone=settings.app_timezone,
        status="running",
        idempotency_key=key,
        started_at=stale_started,
        result_summary={},
    )
    db.add(stale)
    db.commit()
    stale_id = stale.id

    calls = []

    def recoverable(db_session, settings_arg, *, now=None):
        calls.append(now)
        return {"workflow": "wf02", "created": True}

    monkeypatch.setitem(scheduler._ACTIONS, "wf02", recoverable)
    result = execute_workflow(db, settings, "wf02", trigger="scheduled", now=now)
    assert result["executed"] is True and result["status"] == "success"
    assert result["execution_id"] == str(stale_id)
    assert len(calls) == 1
    db.expire_all()
    rows = db.scalars(select(WorkflowExecution).where(WorkflowExecution.workflow_id == "wf02")).all()
    assert len(rows) == 1
    assert rows[0].id == stale_id and rows[0].status == "success"
    assert rows[0].started_at > stale_started
    assert rows[0].error is None


def test_recent_running_execution_is_skipped_without_duplicate_run(db, monkeypatch):
    settings = get_settings()
    now = _local(2026, 12, 15, 10, 12).astimezone(timezone.utc)
    definition = WORKFLOW_DEFINITIONS_BY_ID["wf02"]
    slot = latest_due_slot(definition, now, settings)
    key = idempotency_key_for(definition, slot)
    running = WorkflowExecution(
        workflow_id="wf02",
        trigger="scheduled",
        scheduled_for=slot.astimezone(timezone.utc),
        timezone=settings.app_timezone,
        status="running",
        idempotency_key=key,
        started_at=now - timedelta(minutes=1),
        result_summary={},
    )
    db.add(running)
    db.commit()

    def should_not_run(db_session, settings_arg, *, now=None):
        raise AssertionError("recent running workflow must not run twice")

    monkeypatch.setitem(scheduler._ACTIONS, "wf02", should_not_run)
    result = execute_workflow(db, settings, "wf02", trigger="scheduled", now=now)
    assert result["executed"] is False and result["reason"] == "ALREADY_EXECUTED"
    assert result["execution_id"] == str(running.id) and result["status"] == "running"


def test_scheduled_internal_endpoint_and_legacy_endpoints(client, db):
    settings = get_settings()
    r = client.post("/api/v1/internal/workflows/wf02/run-scheduled")
    assert r.status_code == 401 and r.json()["error"]["code"] == "INTERNAL_AUTH_FAILED"
    r = client.post("/api/v1/internal/workflows/wf02/run-scheduled", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf02" and body["executed"] is True
    r2 = client.post("/api/v1/internal/workflows/wf02/run-scheduled", headers=INTERNAL_HEADERS)
    assert r2.status_code == 200
    assert r2.json()["executed"] is False and r2.json()["reason"] == "ALREADY_EXECUTED"
    r3 = client.post("/api/v1/internal/workflows/wf99/run-scheduled", headers=INTERNAL_HEADERS)
    assert r3.status_code == 404 and r3.json()["error"]["code"] == "WORKFLOW_NOT_FOUND"
    assert settings.app_timezone in {"Asia/Tokyo", "Asia/Shanghai"}
    r4 = client.post("/api/v1/internal/workflows/wf05/enqueue-due-link-checks", headers=INTERNAL_HEADERS)
    assert r4.status_code == 200, r4.text


def test_workflow_api_read_permissions_status_and_manual_run_audit(client, db):
    anon = client.get("/api/v1/workflows")
    assert anon.status_code == 401
    viewer_headers = _login_role(client, db, "viewer")

    r = client.get("/api/v1/workflows")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["timezone"] == get_settings().app_timezone
    assert [item["workflow_id"] for item in data["items"]] == [f"wf0{i}" for i in range(1, 7)]
    assert all(item["name"] and item["schedule_label"] and item["next_run_at"] for item in data["items"])
    assert data["recent_executions"] == []

    # viewer 只读可看，不可人工补跑
    r = client.post("/api/v1/workflows/wf03/run", headers=viewer_headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"

    # admin 缺 CSRF 头不可补跑
    admin_headers = _login_role(client, db, "admin")
    client.cookies.clear()
    resp, admin_headers = login(client, "admin@example.com", PASSWORD)
    assert resp.status_code == 200, resp.text
    r = client.post("/api/v1/workflows/wf03/run")
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"

    # operator 带 CSRF 可以人工补跑
    client.cookies.clear()
    operator_headers = _login_role(client, db, "operator")
    r = client.post("/api/v1/workflows/wf03/run", headers=operator_headers)
    assert r.status_code == 200, r.text
    operator_execution_id = r.json()["execution"]["id"]
    assert r.json()["execution"]["trigger"] == "manual"

    # admin 人工补跑，写执行记录与审计
    client.cookies.clear()
    resp, admin_headers = login(client, "admin@example.com", PASSWORD)
    assert resp.status_code == 200, resp.text
    r = client.post("/api/v1/workflows/wf03/run", headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution"]["workflow_id"] == "wf03"
    assert body["execution"]["trigger"] == "manual"
    assert body["execution"]["status"] == "success"
    assert body["execution"]["triggered_by"]
    execution_id = body["execution"]["id"]
    assert execution_id != operator_execution_id

    db.expire_all()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "workflow.manual_run").order_by(AuditLog.created_at.desc()))
    assert audit is not None
    assert audit.entity_type == "workflow" and audit.entity_id == "wf03"
    assert audit.after_data["status"] == "success" and audit.after_data["execution_id"] == execution_id

    # 人工补跑再次创建新 execution
    r2 = client.post("/api/v1/workflows/wf03/run", headers=admin_headers)
    assert r2.status_code == 200
    assert r2.json()["execution"]["id"] != execution_id
    r = client.get("/api/v1/workflows")
    status = r.json()
    wf03 = next(item for item in status["items"] if item["workflow_id"] == "wf03")
    assert wf03["last_execution"]["id"] == r2.json()["execution"]["id"]
    assert wf03["last_success_at"] is not None
    assert len(status["recent_executions"]) >= 3


def test_manual_run_failure_records_failed_execution_notification_and_audit(client, db, monkeypatch):
    client.cookies.clear()
    admin_headers = _login_role(client, db, "admin")
    r0, admin_headers = login(client, "admin@example.com", PASSWORD)
    assert r0.status_code == 200

    def boom(db_session, settings_arg, *, now=None):
        raise RuntimeError("manual explosion")

    monkeypatch.setitem(scheduler._ACTIONS, "wf04", boom)
    r = client.post("/api/v1/workflows/wf04/run", headers=admin_headers)
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "WORKFLOW_EXECUTION_FAILED"
    db.expire_all()
    rows = db.scalars(select(WorkflowExecution).where(WorkflowExecution.workflow_id == "wf04")).all()
    assert len(rows) == 1 and rows[0].status == "failed" and "manual explosion" in rows[0].error
    notif = db.scalar(select(NotificationLog).where(NotificationLog.event_type == "workflow_failed"))
    assert notif is not None and notif.payload_summary["workflow_id"] == "wf04"
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "workflow.manual_run"))
    assert audit is not None and audit.after_data["status"] == "failed"

    # 其他工作流与状态查询不受影响
    monkeypatch.setitem(scheduler._ACTIONS, "wf04", lambda db_session, settings_arg, *, now=None: {"workflow": "wf04", "created": False})
    r2 = client.post("/api/v1/workflows/wf04/run", headers=admin_headers)
    assert r2.status_code == 200 and r2.json()["execution"]["status"] == "success"
    assert client.get("/api/v1/workflows").status_code == 200


def test_manual_run_app_error_records_failed_audit(client, db, monkeypatch):
    client.cookies.clear()
    _login_role(client, db, "admin")
    r0, admin_headers = login(client, "admin@example.com", PASSWORD)
    assert r0.status_code == 200

    from app.errors import AppError

    def raise_app_error(db_session, settings_arg, *, now=None):
        raise AppError(409, "WORKFLOW_CONFLICT", "simulated app error")

    monkeypatch.setitem(scheduler._ACTIONS, "wf04", raise_app_error)
    r = client.post("/api/v1/workflows/wf04/run", headers=admin_headers)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "WORKFLOW_CONFLICT"
    db.expire_all()
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "workflow.manual_run"))
    assert audit is not None
    assert audit.entity_type == "workflow" and audit.entity_id == "wf04"
    assert audit.after_data["status"] == "failed"
    assert audit.after_data["error_code"] == "WORKFLOW_CONFLICT"
    assert "simulated app error" in audit.after_data["error"]
