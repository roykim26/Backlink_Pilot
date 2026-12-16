from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select

from app.analysis.service import ai_skip_reason, evaluate_opportunity
from app.config import Settings, get_settings
from app.fetching.extract import extract_html
from app.models import (
    AiEvaluation,
    AuditLog,
    BlacklistDomain,
    Domain,
    ExternalApiUsage,
    Job,
    Opportunity,
    PageSnapshot,
    WhitelistDomain,
)
from tests.conftest import login, make_user

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
PUBLIC_IP = "93.184.216.34"


async def _public_resolver(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


def _settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": "postgresql+psycopg://u:p@localhost:5432/test",
        "app_env": "test",
        "cookie_secure": False,
        "ai_enabled": False,
        "external_api_daily_cost_limit_usd": 0.0,
        "external_api_monthly_cost_limit_usd": 0.0,
    }
    base.update(overrides)
    return Settings(**base)


def _make_opp(db, host="example.com", path="/links", query="英語学習 リンク集", opp_type="resource_page") -> Opportunity:
    domain = db.scalar(select(Domain).where(Domain.domain == host))
    if domain is None:
        domain = Domain(domain=host, registrable_domain=host.split(".", 1)[-1], domain_status="active")
        db.add(domain)
        db.flush()
    url = f"https://{host}{path}"
    opp = Opportunity(
        domain_id=domain.id,
        source_url=url,
        normalized_url=url,
        page_title="英語学習 無料リンク集",
        page_description="英語学習に役立つ無料リンク集です。",
        discovery_source="seed",
        discovery_query=query,
        opportunity_type=opp_type,
        language="ja",
    )
    db.add(opp)
    db.commit()
    db.refresh(opp)
    return opp


GOOD_HTML = """<!doctype html><html lang="ja"><head>
<title>英語学習 無料リンク集</title>
<meta name="description" content="英語学習に役立つ無料リンク集です。無料掲載を受け付けています。">
<link rel="canonical" href="https://example.com/links">
</head><body>
<h1>英語学習 無料リンク集</h1><h2>掲載について</h2>
<p>""" + ("英語学習のための無料リンク集です。無料掲載を希望する方は下記フォームから。相互リンク不要です。APIでの投稿可能です。" * 40) + """</p>
<a href="https://example.com/contact">お問い合わせ</a>
<a href="https://example.com/about">運営者情報</a>
<a href="https://example.com/privacy">プライバシーポリシー</a>
<a rel="nofollow" href="https://other.example.org/study">Other Study</a>
<form><input name="url"></form>
</body></html>"""

PAID_HTML = """<html lang="ja"><head><title>有料掲載のご案内</title></head><body>
<h1>掲載について</h1><p>当サイトでは有料掲載のみ受け付けています。掲載料は月額5000円です。</p></body></html>"""


def _attach_snapshot(db, opp: Opportunity, html: str, fetcher_url=None) -> PageSnapshot:
    final_url = fetcher_url or opp.normalized_url
    page = extract_html(html, final_url)
    snap = PageSnapshot(
        opportunity_id=opp.id,
        url=opp.normalized_url,
        final_url=final_url,
        http_status=200,
        fetch_status="success",
        content_hash="deadbeef",
        title=page.title[:300],
        description=page.description[:1000],
        language=page.language,
        extracted=page.to_storage(),
        fetched_at=NOW,
    )
    db.add(snap)
    opp.page_status = "fetched"
    db.commit()
    db.refresh(opp)
    return snap


# ---------------- evaluate_opportunity service ----------------

def test_evaluate_uses_snapshot_scores_and_never_auto_approves(db):
    opp = _make_opp(db)
    _attach_snapshot(db, opp, GOOD_HTML)
    outcome = asyncio.run(evaluate_opportunity(db, _settings(), opp.id, now=NOW))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.status == "evaluated"
    assert outcome.ai_status == "skipped"
    assert opp.page_status == "fetched"
    assert opp.free_status == "free"
    assert opp.exchange_status == "no_exchange"
    assert opp.automation_policy == "allowed"
    assert opp.hard_block_reason is None
    assert opp.review_status in {"pending", "needs_review"} and opp.review_status != "approved"
    assert opp.quality_score is not None and 0 < opp.quality_score <= 100
    bd = opp.score_breakdown
    assert bd["auto_approved"] is False
    assert bd["requires_human_review"] == (opp.review_status == "needs_review")
    assert bd["ai_status"] == "skipped" and bd["ai_skip_reason"] == "AI_DISABLED"
    assert bd["scoring_version"] == "rule-v1"
    assert bd["final_total"] == bd["rule_total"]
    rows = db.scalars(select(AiEvaluation).where(AiEvaluation.opportunity_id == opp.id)).all()
    assert len(rows) == 1 and rows[0].status == "skipped"


def test_evaluate_paid_page_hard_blocks_and_rejects(db):
    opp = _make_opp(db, path="/paid")
    _attach_snapshot(db, opp, PAID_HTML)
    outcome = asyncio.run(evaluate_opportunity(db, _settings(), opp.id, now=NOW))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.status == "evaluated"
    assert opp.hard_block_reason == "PAID_LINK_REQUIRED"
    assert opp.review_status == "rejected"
    assert opp.quality_score == 0
    assert "PAID_LINK_REQUIRED" in opp.risk_flags
    assert opp.score_breakdown["hard_block"] is True
    ev = db.scalar(select(AiEvaluation).where(AiEvaluation.opportunity_id == opp.id))
    assert ev.status == "skipped" and ev.suggestions["reason"] == "HARD_BLOCK"


def test_evaluate_blacklist_blocks_even_with_free_page(db):
    opp = _make_opp(db, host="blocked-example.com", path="/links")
    db.add(BlacklistDomain(domain="blocked-example.com", reason_code="MANUAL_BLOCK", reason_note="test"))
    db.commit()
    _attach_snapshot(db, opp, GOOD_HTML.replace("example.com", "blocked-example.com"))
    asyncio.run(evaluate_opportunity(db, _settings(), opp.id, now=NOW))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert opp.review_status == "rejected"
    assert opp.hard_block_reason == "MANUAL_BLOCK"
    assert opp.quality_score == 0
    assert "BLACKLISTED" in opp.risk_flags


def test_evaluate_ai_success_overrides_total_but_never_approves(db):
    opp = _make_opp(db)
    _attach_snapshot(db, opp, GOOD_HTML)
    settings = _settings(
        ai_enabled=True,
        deepseek_api_key="sk-test",
        ai_daily_request_limit=5,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=10.0,
    )
    ai_payload = {
        "relevance_score": 90, "content_quality_score": 85, "site_legitimacy_score": 88,
        "technical_quality_score": 86, "link_environment_score": 80, "submission_value_score": 82,
        "total_score": 86, "free_status": "free", "exchange_status": "no_exchange",
        "automation_policy": "allowed", "risk_flags": [], "hard_block": False,
        "decision": "recommend_approve",
        "evidence": [{"claim": "無料掲載", "source_url": "https://example.com/links", "confidence": 0.8}],
        "reasoning_summary": "ok", "confidence": 0.8,
    }

    def ai_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(ai_payload, ensure_ascii=False)}}], "usage": {"prompt_tokens": 2000, "completion_tokens": 1000}})

    outcome = asyncio.run(evaluate_opportunity(db, settings, opp.id, now=NOW, ai_transport=httpx.MockTransport(ai_handler)))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.ai_status == "success"
    assert opp.quality_score == 86
    assert opp.review_status == "needs_review"
    bd = opp.score_breakdown
    assert bd["ai_total"] == 86.0 and bd["final_total"] == 86.0 and bd["auto_approved"] is False
    ev = db.scalar(select(AiEvaluation).where(AiEvaluation.opportunity_id == opp.id))
    assert ev.status == "success" and ev.provider == "deepseek" and ev.cost_usd > 0
    usage = db.scalar(select(ExternalApiUsage).where(ExternalApiUsage.provider == "deepseek"))
    assert usage is not None and usage.success is True and usage.cost_usd > 0
    # one request counted against daily limit, still below limit
    assert ai_skip_reason(db, settings, NOW) is None
    # after hitting the limit, the next call is skipped
    settings_limit = _settings(
        ai_enabled=True, deepseek_api_key="sk-test", ai_daily_request_limit=1,
        external_api_daily_cost_limit_usd=1.0, external_api_monthly_cost_limit_usd=10.0,
    )
    assert ai_skip_reason(db, settings_limit, NOW) == "AI_DAILY_REQUEST_LIMIT"


def test_evaluate_ai_conflicts_are_flagged_for_human_review(db):
    opp = _make_opp(db)
    _attach_snapshot(db, opp, GOOD_HTML)
    settings = _settings(
        ai_enabled=True, deepseek_api_key="sk-test", ai_daily_request_limit=5,
        external_api_daily_cost_limit_usd=1.0, external_api_monthly_cost_limit_usd=10.0,
    )
    ai_payload = {
        "relevance_score": 40, "content_quality_score": 30, "site_legitimacy_score": 30,
        "technical_quality_score": 40, "link_environment_score": 20, "submission_value_score": 10,
        "total_score": 32, "free_status": "paid", "exchange_status": "exchange_required",
        "automation_policy": "prohibited", "risk_flags": ["LowQuality"], "hard_block": False,
        "decision": "reject",
        "evidence": [{"claim": "有料の疑い", "source_url": "https://example.com/links", "confidence": 0.6}],
        "reasoning_summary": "not suitable", "confidence": 0.7,
    }

    def ai_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(ai_payload, ensure_ascii=False)}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}})

    outcome = asyncio.run(evaluate_opportunity(db, settings, opp.id, now=NOW, ai_transport=httpx.MockTransport(ai_handler)))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.ai_status == "success"
    assert opp.review_status == "needs_review"
    assert opp.quality_score == 32
    flags = set(opp.risk_flags)
    for f in ("AI_SUGGESTED_REJECT", "AI_FLAGGED_PAID", "AI_CONFLICT_FREE_STATUS", "AI_FLAGGED_EXCHANGE_REQUIRED", "AI_CONFLICT_EXCHANGE_STATUS", "AI_FLAGGED_AUTOMATION_PROHIBITED", "AI_CONFLICT_AUTOMATION_POLICY", "AI_RISK_LOWQUALITY"):
        assert f in flags, (f, flags)


def test_evaluate_ai_skips_on_budget_and_daily_limit_without_calling_api(db):
    settings = _settings(
        ai_enabled=True, deepseek_api_key="sk-test", ai_daily_request_limit=5,
        external_api_daily_cost_limit_usd=1.0, external_api_monthly_cost_limit_usd=10.0,
    )
    db.add(ExternalApiUsage(provider="deepseek", operation="evaluate", success=True, units=1, cost_usd=1.5, occurred_at=NOW))
    db.commit()
    assert ai_skip_reason(db, settings, NOW) == "EXTERNAL_API_BUDGET"

    opp = _make_opp(db)
    _attach_snapshot(db, opp, GOOD_HTML)

    def fail_if_called(request):
        raise AssertionError("AI API must not be called when budget is exhausted")

    outcome = asyncio.run(evaluate_opportunity(db, settings, opp.id, now=NOW, ai_transport=httpx.MockTransport(fail_if_called)))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.ai_status == "skipped"
    assert opp.score_breakdown["ai_skip_reason"] == "EXTERNAL_API_BUDGET"
    assert opp.quality_score is not None
    ev = db.scalar(select(AiEvaluation).where(AiEvaluation.opportunity_id == opp.id))
    assert ev.status == "skipped" and ev.suggestions["reason"] == "EXTERNAL_API_BUDGET"
    # AI_KEY_MISSING
    settings_nokey = _settings(ai_enabled=True, deepseek_api_key="", ai_daily_request_limit=5, external_api_daily_cost_limit_usd=1.0, external_api_monthly_cost_limit_usd=10.0)
    assert ai_skip_reason(db, settings_nokey, NOW) == "AI_KEY_MISSING"


def test_evaluate_fetch_path_with_mock_transport(db):
    opp = _make_opp(db, path="/fresh")
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="not found")
        return httpx.Response(200, text=GOOD_HTML, headers={"content-type": "text/html; charset=utf-8"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await evaluate_opportunity(db, settings, opp.id, client=client, resolver=_public_resolver, now=NOW)

    outcome = asyncio.run(run())
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.status == "evaluated"
    assert opp.page_status == "fetched"
    snap = db.scalar(select(PageSnapshot).where(PageSnapshot.opportunity_id == opp.id, PageSnapshot.fetch_status == "success"))
    assert snap is not None and snap.http_status == 200 and snap.title
    assert opp.quality_score is not None


def test_evaluate_fetch_retryable_error_leaves_opportunity_for_retry(db):
    opp = _make_opp(db, path="/err")
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="")
        return httpx.Response(500, text="server error")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await evaluate_opportunity(db, settings, opp.id, client=client, resolver=_public_resolver, now=NOW)

    outcome = asyncio.run(run())
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.status == "error" and outcome.retryable is True
    assert opp.page_status == "new"
    assert db.scalar(select(func.count()).select_from(AiEvaluation)) == 0


def test_evaluate_missing_opportunity(db):
    outcome = asyncio.run(evaluate_opportunity(db, _settings(), __import__("uuid").uuid4(), now=NOW))
    assert outcome.status == "error" and outcome.error_code == "OPPORTUNITY_NOT_FOUND" and outcome.retryable is False


# ---------------- internal endpoint ----------------

def test_internal_evaluate_endpoint_requires_token_and_returns_result(client, db):
    opp = _make_opp(db)
    _attach_snapshot(db, opp, GOOD_HTML)
    token = get_settings().internal_api_token
    r = client.post(f"/api/v1/internal/opportunities/{opp.id}/evaluate", json={"force_fetch": False})
    assert r.status_code == 401 and r.json()["error"]["code"] == "INTERNAL_AUTH_FAILED"
    r = client.post(f"/api/v1/internal/opportunities/{opp.id}/evaluate", json={"force_fetch": False}, headers={"X-Internal-Token": "wrong-token"})
    assert r.status_code == 401
    r = client.post(f"/api/v1/internal/opportunities/{opp.id}/evaluate", json={"force_fetch": False}, headers={"X-Internal-Token": token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["opportunity_id"] == str(opp.id)
    assert body["status"] == "evaluated"
    assert body["ai_status"] == "skipped"
    assert body["review_status"] != "approved"


# ---------------- public API: enqueue, detail, list filters ----------------

def test_public_evaluate_endpoint_enqueues_single_job_with_audit(client, db):
    admin = make_user(db, email="admin@example.com", role="admin")
    _, headers = login(client, "admin@example.com", "StrongPass!2026")
    opp = _make_opp(db, path="/queue-me")
    r = client.post(f"/api/v1/opportunities/{opp.id}/evaluate", json={"force_fetch": True})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
    r = client.post(f"/api/v1/opportunities/{opp.id}/evaluate", json={"force_fetch": True}, headers=headers)
    assert r.status_code == 202, r.text
    body = r.json()
    job_id = body["job_id"]
    assert body["status"] == "queued" and body["opportunity_id"] == str(opp.id)
    # second request reuses the active job
    r2 = client.post(f"/api/v1/opportunities/{opp.id}/evaluate", json={}, headers=headers)
    assert r2.status_code == 202 and r2.json()["job_id"] == job_id
    db.expire_all()
    jobs = db.scalars(select(Job).where(Job.job_type == "fetch_evaluate_opportunity")).all()
    assert len(jobs) == 1
    job = jobs[0]
    assert job.payload["opportunity_id"] == str(opp.id) and job.payload["force_fetch"] is True
    assert job.status == "queued" and job.priority == 50
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "opportunity.evaluate_requested"))
    assert audit is not None and audit.entity_id == str(opp.id) and audit.actor_id == admin.id
    assert audit.after_data["job_id"] == job_id
    # missing opportunity -> 404
    import uuid
    r3 = client.post(f"/api/v1/opportunities/{uuid.uuid4()}/evaluate", json={}, headers=headers)
    assert r3.status_code == 404 and r3.json()["error"]["code"] == "OPPORTUNITY_NOT_FOUND"
    # viewer cannot enqueue
    make_user(db, email="viewer@example.com", role="viewer")
    _, vheaders = login(client, "viewer@example.com", "StrongPass!2026")
    r4 = client.post(f"/api/v1/opportunities/{opp.id}/evaluate", json={}, headers=vheaders)
    assert r4.status_code == 403 and r4.json()["error"]["code"] == "FORBIDDEN"


def test_public_evaluate_requires_login(client, db):
    opp = _make_opp(db)
    r = client.post(f"/api/v1/opportunities/{opp.id}/evaluate", json={})
    assert r.status_code == 401


def test_opportunity_detail_includes_evaluations_and_snapshots_and_filters(client, db):
    make_user(db, email="admin@example.com", role="admin")
    _, headers = login(client, "admin@example.com", "StrongPass!2026")
    opp = _make_opp(db, path="/detail")
    _attach_snapshot(db, opp, GOOD_HTML)
    asyncio.run(evaluate_opportunity(db, _settings(), opp.id, now=NOW))
    r = client.get(f"/api/v1/opportunities/{opp.id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["snapshots"]) == 1 and body["snapshots"][0]["http_status"] == 200
    assert len(body["evaluations"]) == 1 and body["evaluations"][0]["status"] == "skipped"
    assert body["score_breakdown"]["ai_status"] == "skipped"

    db.expire_all()
    opp_db = db.get(Opportunity, opp.id)
    score = opp_db.quality_score
    r = client.get(f"/api/v1/opportunities?page_size=100&min_score={score}&max_score={score}")
    assert r.status_code == 200 and r.json()["total"] == 1
    r = client.get(f"/api/v1/opportunities?page_size=100&min_score={score + 1}")
    assert r.status_code == 200 and r.json()["total"] == 0
    r = client.get("/api/v1/opportunities?page_size=100&page_status=fetched")
    assert r.json()["total"] == 1
    r = client.get("/api/v1/opportunities?page_size=100&page_status=new")
    assert r.json()["total"] == 0
    for param, val in (("free_status", "free"), ("exchange_status", "no_exchange"), ("automation_policy", "allowed")):
        r = client.get(f"/api/v1/opportunities?page_size=100&{param}={val}")
        assert r.json()["total"] == 1, param
    r = client.get("/api/v1/opportunities?page_size=100&free_status=paid")
    assert r.json()["total"] == 0


# ---------------- blacklist / whitelist CRUD ----------------

def test_blacklist_crud_roles_csrf_and_audit(client, db):
    make_user(db, email="admin@example.com", role="admin")
    make_user(db, email="viewer@example.com", role="viewer")
    # unauthenticated
    assert client.get("/api/v1/blacklist-domains").status_code == 401
    _, headers = login(client, "admin@example.com", "StrongPass!2026")
    # viewer cannot write
    _, vheaders = login(client, "viewer@example.com", "StrongPass!2026")
    r = client.post("/api/v1/blacklist-domains", json={"domain": "spam.example.com", "reason_code": "MANUAL_BLOCK"}, headers=vheaders)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    # restore admin session before continuing
    _, headers = login(client, "admin@example.com", "StrongPass!2026")
    # need csrf
    r = client.post("/api/v1/blacklist-domains", json={"domain": "spam.example.com", "reason_code": "MANUAL_BLOCK"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
    # create normalizes domain
    payload = {"domain": "WWW.Spam.Example.com.", "reason_code": "PAID_LINK_REQUIRED", "reason_note": "paid only"}
    r = client.post("/api/v1/blacklist-domains", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["domain"] == "spam.example.com"
    entry_id = created["id"]
    # duplicate
    r2 = client.post("/api/v1/blacklist-domains", json={"domain": "spam.example.com", "reason_code": "MANUAL_BLOCK"}, headers=headers)
    assert r2.status_code == 409 and r2.json()["error"]["code"] == "BLACKLIST_DOMAIN_EXISTS"
    # invalid reason code
    r3 = client.post("/api/v1/blacklist-domains", json={"domain": "x.example.com", "reason_code": "NOT_A_REASON"}, headers=headers)
    assert r3.status_code == 422
    # list
    r4 = client.get("/api/v1/blacklist-domains?q=spam")
    assert r4.status_code == 200 and r4.json()["total"] == 1
    # patch
    r5 = client.patch(f"/api/v1/blacklist-domains/{entry_id}", json={"reason_code": "MANUAL_BLOCK", "reason_note": "updated"}, headers=headers)
    assert r5.status_code == 200 and r5.json()["reason_code"] == "MANUAL_BLOCK" and r5.json()["reason_note"] == "updated"
    # audit
    db.expire_all()
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.created_at)).all()]
    assert "blacklist.domain_added" in actions and "blacklist.domain_updated" in actions
    updated = db.scalar(select(AuditLog).where(AuditLog.action == "blacklist.domain_updated"))
    assert updated.before_data["reason_code"] == "PAID_LINK_REQUIRED" and updated.after_data["reason_code"] == "MANUAL_BLOCK"
    # delete
    r6 = client.delete(f"/api/v1/blacklist-domains/{entry_id}", headers=headers)
    assert r6.status_code == 200 and r6.json() == {"removed": True, "id": entry_id}
    assert client.get("/api/v1/blacklist-domains").json()["total"] == 0
    assert db.scalar(select(func.count()).select_from(BlacklistDomain)) == 0
    # 404 after delete
    r7 = client.patch(f"/api/v1/blacklist-domains/{entry_id}", json={"reason_note": "x"}, headers=headers)
    assert r7.status_code == 404 and r7.json()["error"]["code"] == "BLACKLIST_ENTRY_NOT_FOUND"


def test_whitelist_crud_and_audit(client, db):
    make_user(db, email="admin@example.com", role="admin")
    _, headers = login(client, "admin@example.com", "StrongPass!2026")
    r = client.post("/api/v1/whitelist-domains", json={"domain": "trusted.example.org", "reason_code": "EDITORIAL_REVIEWED", "reason_note": "known good"}, headers=headers)
    assert r.status_code == 201, r.text
    entry_id = r.json()["id"]
    assert r.json()["domain"] == "trusted.example.org"
    r2 = client.post("/api/v1/whitelist-domains", json={"domain": "trusted.example.org"}, headers=headers)
    assert r2.status_code == 409 and r2.json()["error"]["code"] == "WHITELIST_DOMAIN_EXISTS"
    r3 = client.get("/api/v1/whitelist-domains")
    assert r3.status_code == 200 and r3.json()["total"] == 1
    r4 = client.patch(f"/api/v1/whitelist-domains/{entry_id}", json={"reason_note": "reviewed"}, headers=headers)
    assert r4.status_code == 200 and r4.json()["reason_note"] == "reviewed"
    db.expire_all()
    actions = {a.action for a in db.scalars(select(AuditLog)).all()}
    assert {"whitelist.domain_added", "whitelist.domain_updated"} <= actions
    r5 = client.delete(f"/api/v1/whitelist-domains/{entry_id}", headers=headers)
    assert r5.status_code == 200 and r5.json()["removed"] is True
    assert db.scalar(select(func.count()).select_from(WhitelistDomain)) == 0
    r6 = client.delete(f"/api/v1/whitelist-domains/{entry_id}", headers=headers)
    assert r6.status_code == 404 and r6.json()["error"]["code"] == "WHITELIST_ENTRY_NOT_FOUND"
