from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select

from app.models import AuditLog, Domain, Opportunity, WhitelistDomain
from app.submissions.service import evaluate_ready_gate, prune_stale_policy_verifications
from tests.conftest import login, make_user

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def _record(value: str, **overrides: Any) -> dict[str, Any]:
    data = {
        "value": value,
        "verified_by": "00000000-0000-0000-0000-000000000001",
        "verified_at": NOW.isoformat(),
        "evidence_url": "https://example.com/links",
        "evidence_note": "页面明确写明免费、无需互链，且可通过人工表单提交",
    }
    data.update(overrides)
    return data


def _opp(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "review_status": "approved",
        "hard_block_reason": None,
        "page_status": "fetched",
        "free_status": "free",
        "exchange_status": "no_exchange",
        "automation_policy": "manual_only",
        "submission_method": "form",
        "policy_verification": {
            "free_status": _record("free"),
            "exchange_status": _record("no_exchange"),
            "automation_policy": _record("manual_only"),
            "submission_method": _record("form"),
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _sub(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "submission_method": "form_manual",
        "target_submission_url": "https://example.com/submit",
        "subject": "subject",
        "message_body": "body",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _codes(blockers) -> set[str]:
    return {b.code for b in blockers}


def test_gate_requires_complete_manual_verification_not_inferred_status():
    blockers = _codes(evaluate_ready_gate(_opp(policy_verification={}), "example.com", _sub(), blacklist_entry=None, now=NOW))
    assert {"FREE_STATUS_NOT_VERIFIED", "EXCHANGE_STATUS_NOT_VERIFIED", "AUTOMATION_POLICY_NOT_VERIFIED", "SUBMISSION_METHOD_NOT_VERIFIED"} <= blockers

    # 四要素齐全且与现行政策值一致时通过
    assert evaluate_ready_gate(_opp(), "example.com", _sub(), blacklist_entry=None, now=NOW) == []

    # 证据 URL 或证据摘录缺失不能通过
    broken = _opp(policy_verification={
        "free_status": _record("free", evidence_url=""),
        "exchange_status": _record("no_exchange", evidence_note="  "),
        "automation_policy": _record("manual_only"),
        "submission_method": _record("form"),
    })
    codes = _codes(evaluate_ready_gate(broken, "example.com", _sub(), blacklist_entry=None, now=NOW))
    assert "FREE_STATUS_NOT_VERIFIED" in codes and "EXCHANGE_STATUS_NOT_VERIFIED" in codes

    # 政策值变化后，旧核验记录不能沿用
    changed = _opp(automation_policy="allowed")
    codes = _codes(evaluate_ready_gate(changed, "example.com", _sub(), blacklist_entry=None, now=NOW))
    assert "AUTOMATION_POLICY_NOT_VERIFIED" in codes

    # 提交方式与机会页面核验的申请方式不一致时不能通过
    method_mismatch = _opp(submission_method="email")
    codes = _codes(evaluate_ready_gate(method_mismatch, "example.com", _sub(), blacklist_entry=None, now=NOW))
    assert "SUBMISSION_METHOD_NOT_VERIFIED" in codes

    # 硬性规则不能被完整人工核验或勾选绕过
    hard = _opp(hard_block_reason="PAID_LINK_REQUIRED")
    assert "HARD_BLOCKED" in _codes(evaluate_ready_gate(hard, "example.com", _sub(), blacklist_entry=None, now=NOW))


def test_prune_stale_policy_verifications_drops_only_changed_fields():
    opp = _opp()
    opp.free_status = "unknown"
    opp.automation_policy = "allowed"
    cleaned = prune_stale_policy_verifications(opp)
    assert set(cleaned) == {"exchange_status", "submission_method"}
    assert opp.policy_verification == cleaned


def _make_opp(db, host: str, **overrides) -> Opportunity:
    domain = db.scalar(select(Domain).where(Domain.domain == host))
    if domain is None:
        domain = Domain(domain=host, registrable_domain=host, domain_status="active")
        db.add(domain)
        db.flush()
    url = f"https://{host}/links"
    values = {
        "domain_id": domain.id,
        "source_url": url,
        "normalized_url": url,
        "page_title": "無料リンク集",
        "discovery_source": "seed",
        "opportunity_type": "resource_page",
        "language": "ja",
        "page_status": "fetched",
    }
    values.update(overrides)
    opp = Opportunity(**values)
    db.add(opp)
    db.commit()
    db.refresh(opp)
    return opp


READY_FLAGS = {
    "content_reviewed": True,
    "target_entry_verified": True,
    "free_verified_confirmed": True,
    "no_exchange_verified_confirmed": True,
    "manual_method_confirmed": True,
}


def test_verify_records_evidence_and_ready_gate_enforces_it(app, client, db):
    admin = make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    opp = _make_opp(
        db,
        "policy-verify-example.com",
        review_status="approved",
        review_note="原始审核备注（核验不应覆盖）",
        free_status="free",
        exchange_status="no_exchange",
        automation_policy="manual_only",
        submission_method="form",
    )
    created = client.post("/api/v1/submissions", json={"opportunity_id": str(opp.id)}, headers=headers)
    assert created.status_code == 201, created.text
    sub_id = created.json()["id"]
    patch = client.patch(
        f"/api/v1/submissions/{sub_id}",
        json={"target_submission_url": "https://policy-verify-example.com/submit"},
        headers=headers,
    )
    assert patch.status_code == 200

    # 只有机器推断值/free 字段值、没有人工核验时，即使勾选新确认项也不能 ready
    before = client.post(f"/api/v1/submissions/{sub_id}/ready", json=READY_FLAGS, headers=headers)
    assert before.status_code == 409, before.text
    codes = {b["code"] for b in before.json()["error"]["details"]["blockers"]}
    assert {"FREE_STATUS_NOT_VERIFIED", "EXCHANGE_STATUS_NOT_VERIFIED", "AUTOMATION_POLICY_NOT_VERIFIED", "SUBMISSION_METHOD_NOT_VERIFIED"} <= codes

    # 通用 rules_confirmed 不再替代三项独立确认
    legacy = client.post(
        f"/api/v1/submissions/{sub_id}/ready",
        json={"content_reviewed": True, "target_entry_verified": True, "rules_confirmed": True},
        headers=headers,
    )
    assert legacy.status_code == 400 and legacy.json()["error"]["code"] == "READY_CONFIRMATION_REQUIRED"
    assert {"free_verified_confirmed", "no_exchange_verified_confirmed", "manual_method_confirmed"} <= set(legacy.json()["error"]["details"]["missing"])

    # 缺少证据 URL 不能完成人工核验
    missing_evidence = client.post(
        f"/api/v1/opportunities/{opp.id}/verify",
        json={"free_status": "free", "exchange_status": "no_exchange", "automation_policy": "manual_only", "submission_method": "form", "note": "已人工核验"},
        headers=headers,
    )
    assert missing_evidence.status_code == 422
    assert client.post(
        f"/api/v1/opportunities/{opp.id}/verify",
        json={"free_status": "free", "exchange_status": "no_exchange", "automation_policy": "manual_only", "submission_method": "form", "evidence_url": "/relative", "note": "已人工核验"},
        headers=headers,
    ).status_code == 422

    verified = client.post(
        f"/api/v1/opportunities/{opp.id}/verify",
        json={
            "free_status": "free",
            "exchange_status": "no_exchange",
            "automation_policy": "manual_only",
            "submission_method": "form",
            "evidence_url": "https://policy-verify-example.com/links",
            "note": "页面明确写明免费收录、无需互链、仅人工表单投稿",
        },
        headers=headers,
    )
    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["review_note"] == "原始审核备注（核验不应覆盖）"
    assert set(body["policy_verification"]) == {"free_status", "exchange_status", "automation_policy", "submission_method"}
    for field, expected in (("free_status", "free"), ("exchange_status", "no_exchange"), ("automation_policy", "manual_only"), ("submission_method", "form")):
        record = body["policy_verification"][field]
        assert record["value"] == expected
        assert record["verified_by"] == str(admin.id)
        assert record["verified_at"]
        assert record["evidence_url"] == "https://policy-verify-example.com/links"
        assert record["evidence_note"] == "页面明确写明免费收录、无需互链、仅人工表单投稿"
    audits = db.scalars(select(AuditLog).where(AuditLog.action == "opportunity.verified")).all()
    assert audits and audits[-1].after_data["evidence_url"] == "https://policy-verify-example.com/links"

    # 新确认项仍必须逐项确认
    missing = dict(READY_FLAGS)
    missing["manual_method_confirmed"] = False
    partial = client.post(f"/api/v1/submissions/{sub_id}/ready", json=missing, headers=headers)
    assert partial.status_code == 400 and partial.json()["error"]["code"] == "READY_CONFIRMATION_REQUIRED"
    assert partial.json()["error"]["details"]["missing"] == ["manual_method_confirmed"]

    ready = client.post(f"/api/v1/submissions/{sub_id}/ready", json=READY_FLAGS, headers=headers)
    assert ready.status_code == 200, ready.text
    assert ready.json()["submission_status"] == "ready"

    # 政策值变化后旧核验失效，批准阶段重新检查门禁
    db.expire_all()
    row = db.get(Opportunity, opp.id)
    row.free_status = "paid"
    db.commit()
    approve = client.post(f"/api/v1/submissions/{sub_id}/approve", json={"confirm_rules": True}, headers=headers)
    assert approve.status_code == 409, approve.text
    blocker_codes = {b["code"] for b in approve.json()["error"]["details"]["blockers"]}
    assert "FREE_STATUS_NOT_FREE" in blocker_codes and "FREE_STATUS_NOT_VERIFIED" in blocker_codes


def test_hard_blocked_and_whitelisted_opportunity_cannot_bypass_verify(app, client, db):
    make_user(db, email="admin@example.com", role="admin")
    lr, headers = login(client, "admin@example.com", "StrongPass!2026")
    assert lr.status_code == 200
    opp = _make_opp(
        db,
        "hard-verify-example.com",
        review_status="rejected",
        hard_block_reason="LINK_EXCHANGE_REQUIRED",
        free_status="unknown",
        exchange_status="exchange_required",
    )
    whitelist = client.post(
        f"/api/v1/opportunities/{opp.id}/whitelist-domain",
        json={"reason_code": "TRUSTED", "reason_note": "仅人工标记，不应绕过硬性规则"},
        headers=headers,
    )
    assert whitelist.status_code == 201, whitelist.text
    assert db.scalars(select(WhitelistDomain)).all()
    verify = client.post(
        f"/api/v1/opportunities/{opp.id}/verify",
        json={
            "free_status": "free",
            "exchange_status": "no_exchange",
            "automation_policy": "manual_only",
            "submission_method": "form",
            "evidence_url": "https://hard-verify-example.com/links",
            "note": "试图通过人工核验绕过硬性规则",
        },
        headers=headers,
    )
    assert verify.status_code == 409 and verify.json()["error"]["code"] == "OPPORTUNITY_HARD_BLOCKED"
    db.expire_all()
    row = db.get(Opportunity, opp.id)
    assert row.policy_verification == {}
    assert row.exchange_status == "exchange_required"
