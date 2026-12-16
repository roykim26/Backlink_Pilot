from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import (
    AuditLog,
    BlacklistDomain,
    Domain,
    Opportunity,
    Submission,
    SubmissionRevision,
    WhitelistDomain,
)
from app.submissions.service import evaluate_ready_gate
from app.submissions.template_registry import default_language, list_templates, render_draft
from tests.conftest import login, make_user

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _make_opp(db, host="example.com", path="/links", language="ja", **overrides) -> Opportunity:
    domain = db.scalar(select(Domain).where(Domain.domain == host))
    if domain is None:
        domain = Domain(domain=host, registrable_domain=host.split(".", 1)[-1], domain_status="active")
        db.add(domain)
        db.flush()
    url = f"https://{host}{path}"
    values = {
        "domain_id": domain.id,
        "source_url": url,
        "normalized_url": url,
        "page_title": "英語学習 無料リンク集",
        "page_description": "英語学習に役立つ無料リンク集です。",
        "discovery_source": "seed",
        "discovery_query": "英語学習 リンク集",
        "opportunity_type": "resource_page",
        "language": language,
        "page_status": "fetched",
    }
    values.update(overrides)
    opp = Opportunity(**values)
    db.add(opp)
    db.commit()
    db.refresh(opp)
    return opp


def _audit_actions(db, action: str, entity_id: str | None = None) -> list[AuditLog]:
    stmt = select(AuditLog).where(AuditLog.action == action)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    return db.scalars(stmt).all()


# ---------------- unit tests: templates and ready gate ----------------

def test_templates_are_safe_and_free_only():
    items = list_templates()
    assert [item["language"] for item in items] == ["ja", "en"]
    for item in items:
        assert item["site"]["name"] == "ShikakuCheck"
        assert item["site"]["url"] == "https://shikakucheck.com/"
        assert item["site"]["category"] == "Qualification / Education Information"
        assert item["version"] in {"ja-v1", "en-v1"}
        assert item["model_version"] == "template-only-v1"
        assert "ShikakuCheck" in item["subject"]
        assert "{page_title}" in item["message_template"]
        fields = {f["key"]: f for f in item["form_fields"]}
        assert fields["site_url"]["value"] == "https://shikakucheck.com/"
        assert fields["contact_name"]["value"] is None and fields["contact_name"]["auto_filled"] is False
        assert fields["contact_email"]["value"] is None and fields["contact_email"]["auto_filled"] is False
        assert item["notes"]
    ja = items[0]
    assert "無料" in ja["message_template"] and "相互リンク" in ja["message_template"]
    assert "有料掲載や相互リンクはお受けできません" in ja["message_template"]
    assert "有料" not in ja["site"]["category"]


def test_render_draft_replaces_only_known_placeholders():
    draft = render_draft("ja", page_title="無料リンク集", domain="example.com", url="https://example.com/links")
    assert draft.template_version == "ja-v1" and draft.model_version == "template-only-v1"
    assert "無料リンク集" in draft.message_body
    assert "{page_title}" not in draft.message_body and "{domain}" not in draft.message_body
    assert default_language("ja-JP") == "ja"
    assert default_language("en") == "en" and default_language(None) == "en"
    en = render_draft("en", page_title="Free Links", domain="example.com", url="https://example.com/links")
    assert "Free Links" in en.message_body and "free listing" in en.message_body.lower()


def test_ready_gate_blocks_unapproved_and_non_manual_submission():
    class _Opp:
        review_status = "pending"
        hard_block_reason = None
        page_status = "fetched"
        free_status = "free"
        exchange_status = "no_exchange"
        automation_policy = "allowed"
        submission_method = "form"

    class _Sub:
        submission_method = "api"
        target_submission_url = "https://example.com/submit"
        subject = "subject"
        message_body = "body"

    blockers = evaluate_ready_gate(_Opp(), "example.com", _Sub(), blacklist_entry=None, now=NOW)
    codes = {b.code for b in blockers}
    assert "OPPORTUNITY_NOT_APPROVED" in codes
    assert "AUTO_SUBMIT_NOT_ALLOWED" in codes


# ---------------- API tests ----------------

def test_templates_api_requires_auth(client, db):
    assert client.get("/api/v1/submission-templates").status_code == 401
    make_user(db, email="admin@example.com", role="admin")
    response, _ = login(client, "admin@example.com", "StrongPass!2026")
    assert response.status_code == 200
    data = client.get("/api/v1/submission-templates").json()
    assert len(data["items"]) == 2
    assert data["items"][0]["site"]["name"] == "ShikakuCheck"


def test_full_review_and_submission_workflow(app, client, db):
    admin = make_user(db, email="admin@example.com", role="admin")
    make_user(db, email="viewer@example.com", role="viewer")
    opp = _make_opp(db, host="workflow-example.com")
    assert opp.review_status == "pending"

    # 未登录/低权限不能审核
    assert client.post(f"/api/v1/opportunities/{opp.id}/approve").status_code == 401
    viewer_client = TestClient(app, raise_server_exceptions=False)
    login(viewer_client, "viewer@example.com", "StrongPass!2026")
    vr, vheaders = login(viewer_client, "viewer@example.com", "StrongPass!2026")
    assert vr.status_code == 200
    denied = viewer_client.post(f"/api/v1/opportunities/{opp.id}/approve", headers=vheaders)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "FORBIDDEN"
    assert viewer_client.get("/api/v1/opportunities").status_code == 200
    viewer_client.close()

    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    # 缺 CSRF 不能写
    no_csrf = client.post(f"/api/v1/opportunities/{opp.id}/approve")
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "CSRF_INVALID"

    # 未批准机会不能创建申请
    blocked_create = client.post("/api/v1/submissions", json={"opportunity_id": str(opp.id)}, headers=headers)
    assert blocked_create.status_code == 409 and blocked_create.json()["error"]["code"] == "OPPORTUNITY_NOT_APPROVED"

    approved = client.post(f"/api/v1/opportunities/{opp.id}/approve", json={"note": "内容相关且免费"}, headers=headers)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["review_status"] == "approved" and body["reviewer_id"] == str(admin.id)
    assert body["reviewed_at"] and body["review_note"] == "内容相关且免费"
    assert _audit_actions(db, "opportunity.approved", str(opp.id))

    # 生成草稿（ja 模板，联系信息不自动填写）
    created = client.post(
        "/api/v1/submissions",
        json={"opportunity_id": str(opp.id), "contact_name": "担当者", "contact_email": "owner@example.com"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    sub = created.json()
    sub_id = sub["id"]
    assert sub["submission_status"] == "draft"
    assert sub["language"] == "ja"
    assert sub["template_version"] == "ja-v1" and sub["model_version"] == "template-only-v1"
    assert "ShikakuCheck" in sub["subject"] and "英語学習 無料リンク集" in sub["message_body"]
    assert sub["contact_name"] == "担当者" and sub["contact_email"] == "owner@example.com"
    fields = {f["key"]: f for f in sub["form_fields"]}
    assert fields["contact_name"]["value"] == "担当者" and fields["contact_email"]["value"] == "owner@example.com"
    assert fields["site_url"]["value"] == "https://shikakucheck.com/"
    assert len(sub["revisions"]) == 1 and sub["revisions"][0]["version"] == 1
    assert sub["opportunity"]["id"] == str(opp.id)
    assert _audit_actions(db, "submission.created", sub_id)

    # 同一机会不能建第二个进行中的申请
    dup = client.post("/api/v1/submissions", json={"opportunity_id": str(opp.id)}, headers=headers)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "ACTIVE_SUBMISSION_EXISTS"

    # 未逐项确认不能 ready
    no_confirm = client.post(f"/api/v1/submissions/{sub_id}/ready", json={}, headers=headers)
    assert no_confirm.status_code == 400 and no_confirm.json()["error"]["code"] == "READY_CONFIRMATION_REQUIRED"

    # 未核验 free/no_exchange 时门禁拦截
    gate1 = client.post(
        f"/api/v1/submissions/{sub_id}/ready",
        json={
            "content_reviewed": True,
            "target_entry_verified": True,
            "free_verified_confirmed": True,
            "no_exchange_verified_confirmed": True,
            "manual_method_confirmed": True,
        },
        headers=headers,
    )
    assert gate1.status_code == 409, gate1.text
    blocker_codes = {b["code"] for b in gate1.json()["error"]["details"]["blockers"]}
    assert "FREE_STATUS_NOT_FREE" in blocker_codes
    assert "EXCHANGE_STATUS_NOT_NO_EXCHANGE" in blocker_codes
    assert "TARGET_URL_MISSING" in blocker_codes

    # verify 必填说明
    assert client.post(f"/api/v1/opportunities/{opp.id}/verify", json={"free_status": "free"}, headers=headers).status_code == 422
    verified = client.post(
        f"/api/v1/opportunities/{opp.id}/verify",
        json={
            "free_status": "free",
            "exchange_status": "no_exchange",
            "automation_policy": "manual_only",
            "submission_method": "form",
            "evidence_url": "https://workflow-example.com/links",
            "note": "已人工查看投稿页：免费、无需互链",
        },
        headers=headers,
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["free_status"] == "free" and verified.json()["exchange_status"] == "no_exchange"
    assert _audit_actions(db, "opportunity.verified", str(opp.id))

    # 编辑草稿：修订版本递增，联系信息变化；仍缺入口
    updated = client.patch(
        f"/api/v1/submissions/{sub_id}",
        json={"subject": "【掲載相談】ShikakuCheck 掲載について", "message_body": sub["message_body"] + "\n\n追記：無料掲載のみ希望します。", "change_note": "人工核对措辞"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    upd = updated.json()
    assert upd["revisions"][0]["version"] == 2 and upd["revisions"][0]["change_note"] == "人工核对措辞"
    assert len(upd["revisions"]) == 2
    assert _audit_actions(db, "submission.updated", sub_id)

    # 填写并核验入口
    with_url = client.patch(
        f"/api/v1/submissions/{sub_id}",
        json={"target_submission_url": "https://workflow-example.com/submit", "change_note": "确认投稿入口"},
        headers=headers,
    )
    assert with_url.status_code == 200 and with_url.json()["target_submission_url"] == "https://workflow-example.com/submit"
    ready = client.post(
        f"/api/v1/submissions/{sub_id}/ready",
        json={
            "content_reviewed": True,
            "target_entry_verified": True,
            "free_verified_confirmed": True,
            "no_exchange_verified_confirmed": True,
            "manual_method_confirmed": True,
            "note": "内容与入口已人工核对",
        },
        headers=headers,
    )
    assert ready.status_code == 200, ready.text
    assert ready.json()["submission_status"] == "ready"
    assert ready.json()["approved_by"] is None
    assert _audit_actions(db, "submission.marked_ready", sub_id)

    # 修改 ready 状态内容会退回 draft
    reverted = client.patch(f"/api/v1/submissions/{sub_id}", json={"subject": "改稿"}, headers=headers)
    assert reverted.status_code == 200 and reverted.json()["submission_status"] == "draft"
    back_ready = client.post(
        f"/api/v1/submissions/{sub_id}/ready",
        json={
            "content_reviewed": True,
            "target_entry_verified": True,
            "free_verified_confirmed": True,
            "no_exchange_verified_confirmed": True,
            "manual_method_confirmed": True,
        },
        headers=headers,
    )
    assert back_ready.status_code == 200

    # 未批准申请不能标记已提交
    not_approved = client.post(
        f"/api/v1/submissions/{sub_id}/mark-submitted",
        json={"operator_confirmed": True, "execution_note": "已人工提交"},
        headers=headers,
    )
    assert not_approved.status_code == 409 and not_approved.json()["error"]["code"] == "SUBMISSION_NOT_APPROVED"
    # 批准必须二次确认网站规则
    no_confirm_approve = client.post(f"/api/v1/submissions/{sub_id}/approve", json={}, headers=headers)
    assert no_confirm_approve.status_code == 400 and no_confirm_approve.json()["error"]["code"] == "APPROVAL_CONFIRMATION_REQUIRED"
    approved_sub = client.post(
        f"/api/v1/submissions/{sub_id}/approve",
        json={"confirm_rules": True, "note": "再次确认仅免费掲載"},
        headers=headers,
    )
    assert approved_sub.status_code == 200, approved_sub.text
    appr = approved_sub.json()
    assert appr["submission_status"] == "ready" and appr["approved_by"] == str(admin.id) and appr["approved_at"]
    assert _audit_actions(db, "submission.approved", sub_id)

    # 标记已提交：必须人工确认 + 证据
    assert client.post(f"/api/v1/submissions/{sub_id}/mark-submitted", json={"evidence_urls": ["https://workflow-example.com/done"]}, headers=headers).status_code == 400
    assert client.post(f"/api/v1/submissions/{sub_id}/mark-submitted", json={"operator_confirmed": True}, headers=headers).status_code == 400
    submitted = client.post(
        f"/api/v1/submissions/{sub_id}/mark-submitted",
        json={"operator_confirmed": True, "evidence_urls": ["https://workflow-example.com/done"], "execution_note": "由运营人员手工填写表单并提交"},
        headers=headers,
    )
    assert submitted.status_code == 200, submitted.text
    subm = submitted.json()
    assert subm["submission_status"] == "submitted"
    assert subm["submitted_by"] == str(admin.id) and subm["submitted_at"]
    assert subm["evidence_urls"] == ["https://workflow-example.com/done"]
    assert subm["execution_note"] == "由运营人员手工填写表单并提交"
    assert _audit_actions(db, "submission.marked_submitted", sub_id)

    # 记录第三方反馈
    assert client.post(f"/api/v1/submissions/{sub_id}/record-response", json={"response_status": "replied", "response_note": " "}, headers=headers).status_code == 422
    responded = client.post(
        f"/api/v1/submissions/{sub_id}/record-response",
        json={"response_status": "accepted", "response_note": "对方邮件确认已掲載"},
        headers=headers,
    )
    assert responded.status_code == 200, responded.text
    resp = responded.json()
    assert resp["submission_status"] == "accepted" and resp["response_status"] == "accepted"
    assert resp["response_note"] == "对方邮件确认已掲載"
    assert _audit_actions(db, "submission.response_recorded", sub_id)

    # 列表与详情
    listing = client.get("/api/v1/submissions").json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == sub_id
    detail = client.get(f"/api/v1/submissions/{sub_id}").json()
    assert len(detail["revisions"]) >= 4
    assert detail["opportunity"]["review_status"] == "approved"

    db.expire_all()
    row = db.get(Submission, sub_id)
    assert row.submission_status == "accepted"
    versions = db.scalars(select(SubmissionRevision).where(SubmissionRevision.submission_id == row.id)).all()
    assert len(versions) == len(detail["revisions"])


def test_hard_blocked_and_blacklisted_opportunities_cannot_be_approved_or_drafted(app, client, db):
    make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    hard = _make_opp(db, host="hard-example.com", path="/paid", hard_block_reason="PAID_LINK_REQUIRED", review_status="rejected")
    res = client.post(f"/api/v1/opportunities/{hard.id}/approve", headers=headers)
    assert res.status_code == 409 and res.json()["error"]["code"] == "OPPORTUNITY_HARD_BLOCKED"
    draft = client.post("/api/v1/submissions", json={"opportunity_id": str(hard.id)}, headers=headers)
    assert draft.status_code == 409
    blocked = _make_opp(db, host="blacklisted-example.com", path="/links")
    db.add(BlacklistDomain(domain="blacklisted-example.com", reason_code="SPAM_CONTENT", reason_note="test"))
    db.commit()
    res2 = client.post(f"/api/v1/opportunities/{blocked.id}/approve", headers=headers)
    assert res2.status_code == 409 and res2.json()["error"]["code"] == "DOMAIN_BLACKLISTED"
    # 黑名单在 ready/approve 阶段也能拦住已有草稿
    ok_opp = _make_opp(db, host="late-blacklist-example.com", path="/links")
    assert client.post(f"/api/v1/opportunities/{ok_opp.id}/approve", headers=headers).status_code == 200
    created = client.post("/api/v1/submissions", json={"opportunity_id": str(ok_opp.id)}, headers=headers)
    assert created.status_code == 201
    sid = created.json()["id"]
    patch = client.patch(f"/api/v1/submissions/{sid}", json={"target_submission_url": "https://late-blacklist-example.com/submit"}, headers=headers)
    assert patch.status_code == 200
    client.post(
        f"/api/v1/opportunities/{ok_opp.id}/verify",
        json={
            "free_status": "free",
            "exchange_status": "no_exchange",
            "automation_policy": "allowed",
            "submission_method": "form",
            "evidence_url": "https://late-blacklist-example.com/links",
            "note": "ok",
        },
        headers=headers,
    )
    db.add(BlacklistDomain(domain="late-blacklist-example.com", reason_code="LINK_SELLING", reason_note="late"))
    db.commit()
    gate = client.post(
        f"/api/v1/submissions/{sid}/ready",
        json={
            "content_reviewed": True,
            "target_entry_verified": True,
            "free_verified_confirmed": True,
            "no_exchange_verified_confirmed": True,
            "manual_method_confirmed": True,
        },
        headers=headers,
    )
    assert gate.status_code == 409
    codes = {b["code"] for b in gate.json()["error"]["details"]["blockers"]}
    assert "DOMAIN_BLACKLISTED" in codes


def test_block_and_whitelist_domain_actions_and_audit(app, client, db):
    make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    opp = _make_opp(db, host="block-action-example.com", path="/links")
    assert client.post(f"/api/v1/opportunities/{opp.id}/approve", headers=headers).status_code == 200
    blocked = client.post(
        f"/api/v1/opportunities/{opp.id}/block-domain",
        json={"reason_code": "PAID_LINK_REQUIRED", "reason_note": "掲載料が必要", "note": "投稿ページに有料掲載と記載"},
        headers=headers,
    )
    assert blocked.status_code == 201, blocked.text
    entry = blocked.json()
    assert entry["domain"] == "block-action-example.com" and entry["reason_code"] == "PAID_LINK_REQUIRED"
    db.expire_all()
    opp_row = db.get(Opportunity, opp.id)
    assert opp_row.review_status == "rejected" and opp_row.hard_block_reason == "PAID_LINK_REQUIRED"
    assert opp_row.quality_score == 0 and "BLACKLISTED" in opp_row.risk_flags
    assert _audit_actions(db, "blacklist.domain_added", entry["id"])
    assert _audit_actions(db, "opportunity.domain_blocked", str(opp.id))
    # 被拉黑后该域名其它机会也不能批准，也不能 verify
    other = _make_opp(db, host="block-action-example.com", path="/other")
    assert client.post(f"/api/v1/opportunities/{other.id}/approve", headers=headers).status_code == 409
    assert client.post(
        f"/api/v1/opportunities/{other.id}/verify",
        json={"free_status": "free", "evidence_url": "https://block-action-example.com/other", "note": "try"},
        headers=headers,
    ).status_code == 409
    # 白名单：不绕过硬性规则，但可记录
    wl_opp = _make_opp(db, host="whitelist-example.com", path="/links")
    wl = client.post(f"/api/v1/opportunities/{wl_opp.id}/whitelist-domain", json={"reason_code": "TRUSTED", "reason_note": "长期可信站点"}, headers=headers)
    assert wl.status_code == 201, wl.text
    assert _audit_actions(db, "whitelist.domain_added", wl.json()["id"])
    assert _audit_actions(db, "opportunity.domain_whitelisted", str(wl_opp.id))
    assert client.post(f"/api/v1/opportunities/{wl_opp.id}/whitelist-domain", json={}, headers=headers).status_code == 409
    hard = _make_opp(db, host="whitelist-hard-example.com", path="/paid", hard_block_reason="LINK_EXCHANGE_REQUIRED")
    assert client.post(f"/api/v1/opportunities/{hard.id}/whitelist-domain", json={"reason_note": "whitelisted"}, headers=headers).status_code == 201
    still_blocked = client.post(f"/api/v1/opportunities/{hard.id}/approve", headers=headers)
    assert still_blocked.status_code == 409 and still_blocked.json()["error"]["code"] == "OPPORTUNITY_HARD_BLOCKED"


def test_reject_requires_note_and_needs_research_audited(client, db):
    make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    opp = _make_opp(db, host="review-notes-example.com", path="/links")
    assert client.post(f"/api/v1/opportunities/{opp.id}/reject", json={"note": "   "}, headers=headers).status_code == 400
    rejected = client.post(f"/api/v1/opportunities/{opp.id}/reject", json={"note": "主题不相关"}, headers=headers)
    assert rejected.status_code == 200 and rejected.json()["review_status"] == "rejected"
    assert _audit_actions(db, "opportunity.rejected", str(opp.id))
    research = client.post(f"/api/v1/opportunities/{opp.id}/needs-research", json={"note": "需要确认是否付费"}, headers=headers)
    assert research.status_code == 200 and research.json()["review_status"] == "needs_review"
    assert _audit_actions(db, "opportunity.needs_research", str(opp.id))


def test_api_method_submission_cannot_be_marked_submitted(app, client, db):
    admin = make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    opp = _make_opp(db, host="api-method-example.com", path="/links", review_status="approved", free_status="free", exchange_status="no_exchange", automation_policy="allowed", submission_method="form")
    row = Submission(
        opportunity_id=opp.id,
        submission_status="ready",
        submission_method="api",
        target_submission_url="https://api-method-example.com/submit",
        subject="subj",
        message_body="body",
        language="en",
        approved_by=admin.id,
        approved_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    res = client.post(
        f"/api/v1/submissions/{row.id}/mark-submitted",
        json={"operator_confirmed": True, "execution_note": "try auto"},
        headers=headers,
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] in {"AUTO_SUBMIT_NOT_ALLOWED", "READY_GATE_BLOCKED"}
    assert client.post(f"/api/v1/submissions/{row.id}/approve", json={"confirm_rules": True}, headers=headers).status_code == 409


def test_database_check_rejects_submitted_without_approval_or_evidence(db):
    from sqlalchemy.exc import IntegrityError

    opp = _make_opp(db, host="db-check-example.com", path="/links")
    bad = Submission(
        opportunity_id=opp.id,
        submission_status="submitted",
        submission_method="form_manual",
        target_submission_url="https://db-check-example.com/submit",
        subject="s",
        message_body="b",
        language="en",
    )
    db.add(bad)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
