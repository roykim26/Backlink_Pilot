from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.models import (
    Backlink,
    DiscoveryRun,
    Domain,
    Job,
    Keyword,
    LinkCheck,
    NotificationLog,
    Opportunity,
    Submission,
)
from tests.conftest import login, make_user

REPO_ROOT = Path(__file__).resolve().parents[3]
INTERNAL_HEADERS = {"X-Internal-Token": os.environ["INTERNAL_API_TOKEN"]}


def _admin(client, db):
    make_user(db, email="admin@example.com", password="StrongPass!2026", role="admin")
    resp, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert resp.status_code == 200, resp.text
    return headers


def _make_opp(db, host="links.example.com", path="/resources", *, source="seed", review_status="approved", **overrides) -> Opportunity:
    domain = db.scalar(select(Domain).where(Domain.domain == host))
    if domain is None:
        domain = Domain(domain=host, registrable_domain=host.split(".", 1)[-1] if not host.endswith(".jp") else ".".join(host.split(".")[-2:]), domain_status="active")
        db.add(domain)
        db.flush()
    url = f"https://{host}{path}"
    values = dict(
        domain_id=domain.id,
        source_url=url,
        normalized_url=url,
        discovery_source=source,
        opportunity_type="resource_page",
        page_status="fetched",
        review_status=review_status,
    )
    values.update(overrides)
    opp = Opportunity(**values)
    db.add(opp)
    db.commit()
    db.refresh(opp)
    return opp


def _make_backlink(db, opp: Opportunity, *, page: str | None = None, target="https://shikakucheck.com/", rel=None, link_status="uncertain", indexability="unknown") -> Backlink:
    backlink = Backlink(
        opportunity_id=opp.id,
        referring_page_url=page or opp.normalized_url,
        target_url=target,
        anchor_text="ShikakuCheck",
        rel_values=rel or [],
        link_status=link_status,
        indexability=indexability,
    )
    db.add(backlink)
    db.commit()
    db.refresh(backlink)
    return backlink


# ---------------- backlinks API ----------------

def test_backlinks_create_list_filter_and_audit(client, db, app):
    headers = _admin(client, db)
    opp = _make_opp(db)
    payload = {
        "opportunity_id": str(opp.id),
        "referring_page_url": "https://links.example.com/resources",
        "target_url": "https://shikakucheck.com/",
        "anchor_text": "ShikakuCheck",
        "rel_values": ["noopener"],
        "notes": "人工确认已上线",
    }
    r = client.post("/api/v1/backlinks", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["opportunity_id"] == str(opp.id)
    assert body["link_status"] == "uncertain"
    assert body["indexability"] == "unknown"
    assert body["domain"] == "links.example.com"
    backlink_id = body["id"]

    # 重复登记（URL 末尾斜杠不敏感）→ 409
    dup = dict(payload, referring_page_url="https://links.example.com/resources/")
    r = client.post("/api/v1/backlinks", json=dup, headers=headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "BACKLINK_ALREADY_EXISTS"

    # 不存在机会 / 申请不属于机会 / 申请不存在
    r = client.post("/api/v1/backlinks", json=dict(payload, opportunity_id=str(uuid.uuid4())), headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "OPPORTUNITY_NOT_FOUND"
    r = client.post("/api/v1/backlinks", json=dict(payload, submission_id=str(uuid.uuid4())), headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "SUBMISSION_NOT_FOUND"
    other = _make_opp(db, host="other.example.com", path="/x")
    sub_other = Submission(opportunity_id=other.id, submission_status="draft", submission_method="form_manual", language="ja")
    db.add(sub_other)
    db.commit()
    r = client.post("/api/v1/backlinks", json=dict(payload, submission_id=str(sub_other.id)), headers=headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "SUBMISSION_OPPORTUNITY_MISMATCH"

    # 缺 CSRF → 403
    r = client.post("/api/v1/backlinks", json=payload)
    assert r.status_code in (401, 403)

    # 列表与筛选
    r = client.get("/api/v1/backlinks", headers=headers)
    assert r.status_code == 200 and r.json()["total"] == 1
    r = client.get("/api/v1/backlinks", params={"q": "shikaku", "link_status": "uncertain"}, headers=headers)
    assert r.json()["total"] == 1
    r = client.get("/api/v1/backlinks", params={"link_status": "active"}, headers=headers)
    assert r.json()["total"] == 0
    r = client.get("/api/v1/backlinks", params={"opportunity_id": str(opp.id)}, headers=headers)
    assert r.json()["total"] == 1
    with TestClient(app) as anon:
        assert anon.get("/api/v1/backlinks").status_code == 401

    # 外链详情：存在返回完整字段，不存在 404，未登录 401
    r = client.get(f"/api/v1/backlinks/{backlink_id}", headers=headers)
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["id"] == backlink_id
    assert detail["domain"] == "links.example.com"
    assert detail["opportunity_url"] == "https://links.example.com/resources"
    assert detail["opportunity_title"] == opp.page_title
    assert detail["target_url"] == "https://shikakucheck.com/"
    r = client.get(f"/api/v1/backlinks/{uuid.uuid4()}", headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "BACKLINK_NOT_FOUND"
    with TestClient(app) as anon:
        assert anon.get(f"/api/v1/backlinks/{backlink_id}").status_code == 401

    # 审计已记录
    audit = client.get("/api/v1/audit-logs", params={"entity_type": "backlink"}, headers=headers)
    assert audit.status_code == 200
    actions = {item["action"] for item in audit.json()["items"]}
    assert "backlink.created" in actions


def test_backlink_check_queue_is_idempotent_and_checks_history(client, db):
    make_user(db, email="viewer@example.com", password="StrongPass!2026", role="viewer")
    _, viewer_headers = login(client, "viewer@example.com", "StrongPass!2026")
    headers = _admin(client, db)
    opp = _make_opp(db)
    backlink = _make_backlink(db, opp)

    r = client.post(f"/api/v1/backlinks/{backlink.id}/check", headers=headers)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert r.json()["status"] == "queued"
    # 重复触发返回同一个活跃任务
    r2 = client.post(f"/api/v1/backlinks/{backlink.id}/check", headers=headers)
    assert r2.status_code == 202 and r2.json()["job_id"] == job_id
    jobs = db.scalars(select(Job).where(Job.job_type == "check_link")).all()
    assert len(jobs) == 1 and jobs[0].priority == 50 and jobs[0].payload["backlink_id"] == str(backlink.id)

    # 完成后可再入队
    jobs[0].status = "succeeded"
    db.commit()
    r3 = client.post(f"/api/v1/backlinks/{backlink.id}/check", headers=headers)
    assert r3.status_code == 202 and r3.json()["job_id"] != job_id

    # viewer 不可写
    r = client.post(f"/api/v1/backlinks/{backlink.id}/check", headers=viewer_headers)
    assert r.status_code == 403
    # 不存在
    r = client.post(f"/api/v1/backlinks/{uuid.uuid4()}/check", headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "BACKLINK_NOT_FOUND"

    # 检查历史倒序 + 分页
    for idx in range(3):
        db.add(LinkCheck(backlink_id=backlink.id, checked_at=datetime(2026, 12, 1 + idx, tzinfo=timezone.utc), fetch_status="success", http_status=200, link_found=True))
    db.commit()
    r = client.get(f"/api/v1/backlinks/{backlink.id}/checks", params={"page_size": 2}, headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 3 and len(data["items"]) == 2
    assert data["items"][0]["checked_at"].startswith("2026-12-03")
    r = client.get(f"/api/v1/backlinks/{backlink.id}/checks", params={"page": 2, "page_size": 2}, headers=headers)
    assert len(r.json()["items"]) == 1
    r = client.get(f"/api/v1/backlinks/{uuid.uuid4()}/checks", headers=headers)
    assert r.status_code == 404


# ---------------- notifications / dashboard ----------------

def test_notifications_list_and_filter(client, db, app):
    headers = _admin(client, db)
    db.add_all([
        NotificationLog(channel="in_app", event_type="link_missing", payload_summary={"backlink_id": "a"}, status="created"),
        NotificationLog(channel="in_app", event_type="review_pending", payload_summary={}, status="created"),
    ])
    db.commit()
    r = client.get("/api/v1/notifications", headers=headers)
    assert r.status_code == 200 and r.json()["total"] == 2
    r = client.get("/api/v1/notifications", params={"event_type": "link_missing"}, headers=headers)
    assert r.json()["total"] == 1 and r.json()["items"][0]["event_type"] == "link_missing"
    with TestClient(app) as anon:
        assert anon.get("/api/v1/notifications").status_code == 401


def test_dashboard_summary_reflects_real_data(client, db, app):
    headers = _admin(client, db)
    r = client.get("/api/v1/dashboard/summary", headers=headers)
    assert r.status_code == 200
    empty = r.json()
    assert empty["total_opportunities"] == 0
    assert empty["total_backlinks"] == 0
    assert len(empty["weekly_new_trend"]) == 7
    assert empty["failed_jobs_7d"] == 0

    opp1 = _make_opp(db, path="/a", review_status="pending")
    opp2 = _make_opp(db, path="/b", review_status="approved")
    opp3 = _make_opp(db, path="/c", review_status="approved", source="csv")
    _make_opp(db, path="/blocked", review_status="pending", hard_block_reason="PAID_LINK_REQUIRED")
    _make_backlink(db, opp2, page="https://links.example.com/b", link_status="active", indexability="indexable")
    _make_backlink(db, opp2, page="https://links.example.com/b2", link_status="missing")
    _make_backlink(db, opp3, page="https://links.example.com/c", link_status="uncertain")
    db.add(Submission(opportunity_id=opp2.id, submission_status="pending", submission_method="form_manual", language="ja", response_status="none"))
    db.add(Job(job_type="check_link", payload={}, status="failed", attempts=3, max_attempts=3))
    db.commit()
    data = client.get("/api/v1/dashboard/summary", headers=headers).json()
    assert data["total_opportunities"] == 4
    assert data["new_opportunities_7d"] == 4
    assert data["pending_review_count"] == 1
    assert data["approved_awaiting_prep_count"] == 1
    assert data["total_backlinks"] == 3
    assert data["verified_active_links"] == 1
    assert data["missing_links"] == 1
    assert data["uncertain_links"] == 1
    assert data["invalid_or_uncertain_links"] == 2
    assert data["applications_total"] == 1
    assert data["submitted_awaiting_feedback_count"] == 1
    assert data["failed_jobs_7d"] == 1
    sources = {item["discovery_source"]: item for item in data["channel_conversion"]}
    assert sources["seed"]["total"] == 3 and sources["seed"]["approved"] == 1
    assert sources["csv"]["total"] == 1
    assert sum(p["count"] for p in data["weekly_new_trend"]) == 4
    with TestClient(app) as anon:
        assert anon.get("/api/v1/dashboard/summary").status_code == 401


# ---------------- internal token & workflows ----------------

def test_internal_endpoints_require_token(client, db):
    r = client.post("/api/v1/internal/workflows/wf01/daily-discovery")
    assert r.status_code == 401 and r.json()["error"]["code"] == "INTERNAL_AUTH_FAILED"
    r = client.post("/api/v1/internal/workflows/wf01/daily-discovery", headers={"X-Internal-Token": "wrong"})
    assert r.status_code == 401
    r = client.get("/api/v1/internal/workflows/wf06/weekly-report")
    assert r.status_code == 401
    r = client.post(f"/api/v1/internal/backlinks/{uuid.uuid4()}/check")
    assert r.status_code == 401


def test_workflow_wf01_is_idempotent_and_schedules_keywords(client, db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "seed_urls", "https://links.example.com/resources")
    monkeypatch.setattr(settings, "seed_enabled", True)
    monkeypatch.setattr(settings, "search_provider", "none")
    monkeypatch.setattr(settings, "rss_enabled", False)
    db.add_all([
        Keyword(keyword="大学 リンク集", language="ja", country_code="JP", priority=5, enabled=True, run_frequency="daily"),
        Keyword(keyword="manual only", language="en", country_code="US", priority=1, enabled=True, run_frequency="manual"),
    ])
    db.commit()
    r = client.post("/api/v1/internal/workflows/wf01/daily-discovery", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf01"
    assert body["created_count"] == 1
    assert body["created"][0]["provider"] == "seed"
    assert any(s["reason"] == "MANUAL_FREQUENCY" for s in body["skipped"])
    run = db.scalar(select(DiscoveryRun))
    assert run is not None and run.provider == "seed"
    jobs = db.scalars(select(Job).where(Job.job_type == "discover_run")).all()
    assert len(jobs) == 1 and jobs[0].payload["run_id"] == str(run.id)
    # 同日重跑不重复建 run/job
    r2 = client.post("/api/v1/internal/workflows/wf01/daily-discovery", headers=INTERNAL_HEADERS)
    assert r2.status_code == 200
    assert r2.json()["created_count"] == 0
    assert db.scalar(select(DiscoveryRun).where(DiscoveryRun.id == run.id)) is not None
    from sqlalchemy import func
    assert db.scalar(select(func.count()).select_from(DiscoveryRun)) == 1
    assert db.scalar(select(func.count()).select_from(Job).where(Job.job_type == "discover_run")) == 1


def test_workflow_wf02_enqueues_pending_opportunities_once(client, db):
    _admin(client, db)
    opp_pending = _make_opp(db, path="/p1", review_status="pending")
    opp_blocked = _make_opp(db, path="/p2", review_status="pending", hard_block_reason="SPAM_CONTENT")
    opp_approved = _make_opp(db, path="/p3", review_status="approved")
    r = client.post("/api/v1/internal/workflows/wf02/enqueue-evaluations", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf02" and body["enqueued_count"] == 1
    assert body["enqueued"][0]["opportunity_id"] == str(opp_pending.id)
    jobs = db.scalars(select(Job).where(Job.job_type == "fetch_evaluate_opportunity")).all()
    assert len(jobs) == 1 and jobs[0].payload["opportunity_id"] == str(opp_pending.id)
    # 重复调度幂等
    r2 = client.post("/api/v1/internal/workflows/wf02/enqueue-evaluations", headers=INTERNAL_HEADERS)
    body2 = r2.json()
    assert body2["enqueued_count"] == 0
    assert any(s["reason"] == "ALREADY_QUEUED" for s in body2["skipped"])
    assert db.scalar(select(DiscoveryRun)) is None
    assert opp_blocked.id != opp_pending.id and opp_approved.id != opp_pending.id


def test_workflow_wf03_and_wf04_and_wf05_and_wf06(client, db):
    _admin(client, db)
    high = _make_opp(db, path="/high", review_status="pending", quality_score=88)
    _make_opp(db, path="/low", review_status="pending", quality_score=40)
    r = client.post("/api/v1/internal/workflows/wf03/notify-pending", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf03" and body["created"] is True
    assert body["pending_count"] == 2 and body["high_score_count"] == 1
    notif = db.get(NotificationLog, uuid.UUID(body["notification_id"]))
    assert notif is not None and notif.event_type == "pending_review_summary" and notif.channel == "in_app"
    assert notif.payload_summary["high_score_count"] == 1
    # 同日幂等
    r2 = client.post("/api/v1/internal/workflows/wf03/notify-pending", headers=INTERNAL_HEADERS)
    assert r2.json()["created"] is False and r2.json()["reason"] == "ALREADY_NOTIFIED_TODAY"

    # WF-04: 已提交且 8 天前提交、无回复的申请 → 提醒
    opp = _make_opp(db, path="/sub", review_status="approved")
    from app.models import User
    admin_user = db.scalar(select(User).where(User.email == "admin@example.com"))
    sub = Submission(
        opportunity_id=opp.id,
        submission_status="submitted",
        submission_method="form_manual",
        language="ja",
        approved_by=admin_user.id,
        approved_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        submitted_by=admin_user.id,
        submitted_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        execution_note="已人工提交",
        response_status="none",
    )
    db.add(sub)
    db.commit()
    r = client.post("/api/v1/internal/workflows/wf04/followup-reminders", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf04" and body["created_count"] == 1 and body["eligible_count"] == 1
    r2 = client.post("/api/v1/internal/workflows/wf04/followup-reminders", headers=INTERNAL_HEADERS)
    assert r2.json()["created_count"] == 0

    # WF-05: 到期外链入队（从未验证过 → eligible）
    bl = _make_backlink(db, opp, page="https://links.example.com/resources")
    r = client.post("/api/v1/internal/workflows/wf05/enqueue-due-link-checks", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow"] == "wf05" and body["eligible_count"] == 1 and body["enqueued_count"] == 1
    assert body["enqueued"][0]["backlink_id"] == str(bl.id)
    r2 = client.post("/api/v1/internal/workflows/wf05/enqueue-due-link-checks", headers=INTERNAL_HEADERS)
    assert r2.json()["enqueued_count"] == 0
    assert any(s["reason"] == "ALREADY_QUEUED" for s in r2.json()["skipped"])

    # WF-06: 报告实时查询 + 每周站内通知幂等
    r = client.get("/api/v1/internal/workflows/wf06/weekly-report", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["workflow"] == "wf06" and "week" in report
    for key in ("discovery", "opportunities", "submissions", "backlinks", "failed_jobs", "external_api", "ai_evaluations"):
        assert key in report
    assert report["opportunities"]["new_count"] == 3
    r = client.post("/api/v1/internal/workflows/wf06/weekly-report/notify", headers=INTERNAL_HEADERS)
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True
    r2 = client.post("/api/v1/internal/workflows/wf06/weekly-report/notify", headers=INTERNAL_HEADERS)
    assert r2.json()["created"] is False and r2.json()["reason"] == "ALREADY_NOTIFIED_THIS_WEEK"
    weekly = db.scalars(select(NotificationLog).where(NotificationLog.event_type == "weekly_report")).all()
    assert len(weekly) == 1 and weekly[0].payload_summary["week"] == report["week"]


# ---------------- migration & n8n assets ----------------

def test_sprint5_migration_index_and_append_only_link_checks(db):
    idx = db.execute(
        text("SELECT indexname FROM pg_indexes WHERE tablename = 'backlinks' AND indexname = 'ix_backlinks_referring_page_url'")
    ).scalar_one_or_none()
    assert idx == "ix_backlinks_referring_page_url"
    domain_id = db.execute(text("INSERT INTO domains (domain) VALUES ('s5.example') RETURNING id")).scalar_one()
    opp_id = db.execute(text("INSERT INTO opportunities (domain_id, source_url, normalized_url, discovery_source) VALUES (:d, 'https://s5.example/a', 'https://s5.example/a', 'seed') RETURNING id"), {"d": domain_id}).scalar_one()
    bl_id = db.execute(text("INSERT INTO backlinks (opportunity_id, referring_page_url, target_url) VALUES (:o, 'https://s5.example/a', 'https://shikakucheck.com/') RETURNING id"), {"o": opp_id}).scalar_one()
    check_id = db.execute(text("INSERT INTO link_checks (backlink_id, checked_at, fetch_status, http_status, link_found) VALUES (:b, now(), 'success', 200, true) RETURNING id"), {"b": bl_id}).scalar_one()
    db.commit()
    with pytest.raises(DBAPIError) as exc:
        db.execute(text("UPDATE link_checks SET http_status = 404 WHERE id = :id"), {"id": check_id})
        db.commit()
    assert "append-only" in str(exc.value)
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM link_checks WHERE id = :id"), {"id": check_id})
        db.commit()
    db.rollback()


def test_n8n_workflow_json_files_are_valid_and_secret_free():
    wf_dir = REPO_ROOT / "n8n" / "workflows"
    files = sorted(wf_dir.glob("wf-*.json"))
    assert [p.name for p in files] == [
        "wf-01-daily-discovery.json",
        "wf-02-fetch-and-score.json",
        "wf-03-review-notifications.json",
        "wf-04-followup-reminders.json",
        "wf-05-link-verification.json",
        "wf-06-weekly-report.json",
    ]
    for path in files:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        assert data["active"] is False, path.name
        assert isinstance(data["nodes"], list) and data["nodes"], path.name
        assert isinstance(data["connections"], dict), path.name
        assert "" not in [n.get("name") for n in data["nodes"]], path.name
        names = {n["name"] for n in data["nodes"]}
        for source, outputs in data["connections"].items():
            assert source in names, (path.name, source)
            for output_groups in outputs.values():
                for group in output_groups:
                    for conn in group:
                        assert conn["node"] in names, (path.name, conn)
        # 不含硬编码内部令牌/密钥；令牌走 $env 注入
        assert "test-internal" not in raw.lower()
        assert "CHANGE_ME" not in raw
        assert "X-Internal-Token" in raw
        assert "$env.BACKLINKPILOT_INTERNAL_TOKEN" in raw
        assert "$env.BACKLINKPILOT_API_URL" in raw

def test_n8n_workflows_cover_required_endpoints():
    wf_dir = REPO_ROOT / "n8n" / "workflows"
    multi = "".join(p.read_text(encoding="utf-8") for p in sorted(wf_dir.glob("wf-*.json")))
    for endpoint in (
        "/workflows/wf01/daily-discovery",
        "/workflows/wf02/enqueue-evaluations",
        "/workflows/wf03/notify-pending",
        "/workflows/wf04/followup-reminders",
        "/workflows/wf05/enqueue-due-link-checks",
        "/workflows/wf06/weekly-report",
    ):
        assert endpoint in multi, endpoint