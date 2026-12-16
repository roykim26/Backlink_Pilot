from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BlacklistDomain, Opportunity, WhitelistDomain

SUBMISSION_METHOD_MAP = {
    "form": "form_manual",
    "email": "email_manual",
    "editorial": "editorial_manual",
    "manual": "form_manual",
}
MANUAL_SUBMISSION_METHODS = {"form_manual", "email_manual", "editorial_manual"}
ACTIVE_SUBMISSION_STATUSES = ("draft", "ready", "submitted", "pending", "accepted")
EDITABLE_SUBMISSION_STATUSES = ("draft", "ready")
POLICY_VERIFICATION_FIELDS = ("free_status", "exchange_status", "automation_policy", "submission_method")
VERIFICATION_RECORD_FIELDS = ("verified_by", "verified_at", "evidence_url", "evidence_note")
SUBMISSION_METHOD_VERIFICATION_VALUES = {
    "form_manual": {"form", "manual"},
    "email_manual": {"email"},
    "editorial_manual": {"editorial"},
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _domain_matches(entry_domain: str, host: str) -> bool:
    entry = (entry_domain or "").strip().lower().strip(".")
    target = (host or "").strip().lower().strip(".")
    if not entry or not target:
        return False
    return target == entry or target.endswith("." + entry)


def _is_active(entry: BlacklistDomain | WhitelistDomain, now: datetime) -> bool:
    return entry.expires_at is None or entry.expires_at > now


def get_active_blacklist_entry(db: Session, domain_name: str, now: datetime | None = None) -> BlacklistDomain | None:
    now = now or utcnow()
    entries = db.scalars(select(BlacklistDomain)).all()
    for entry in entries:
        if _domain_matches(entry.domain, domain_name) and _is_active(entry, now):
            return entry
    return None


def get_active_whitelist_entry(db: Session, domain_name: str, now: datetime | None = None) -> WhitelistDomain | None:
    now = now or utcnow()
    entries = db.scalars(select(WhitelistDomain)).all()
    for entry in entries:
        if _domain_matches(entry.domain, domain_name) and _is_active(entry, now):
            return entry
    return None


def has_complete_verification(record: Any, allowed_values: set[str]) -> bool:
    """人工核验记录必须同时具备值、核验人、时间、证据 URL 与证据摘录/说明。"""
    if not isinstance(record, dict):
        return False
    if record.get("value") not in allowed_values:
        return False
    for key in VERIFICATION_RECORD_FIELDS:
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            return False
    return True


def prune_stale_policy_verifications(opportunity: Any) -> dict[str, Any]:
    """政策值变化后使旧的人工核验失效；返回清理后的核验字典。"""
    current = dict(getattr(opportunity, "policy_verification", None) or {})
    if not current:
        return {}
    cleaned: dict[str, Any] = {}
    for field in POLICY_VERIFICATION_FIELDS:
        record = current.get(field)
        if not isinstance(record, dict):
            continue
        if record.get("value") == getattr(opportunity, field, None):
            cleaned[field] = record
    if cleaned != current:
        opportunity.policy_verification = cleaned
    return cleaned


@dataclass(frozen=True)
class GateBlocker:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def evaluate_ready_gate(
    opportunity: Opportunity,
    domain_name: str,
    submission: Any,
    *,
    blacklist_entry: BlacklistDomain | None,
    now: datetime | None = None,
) -> list[GateBlocker]:
    """规格 7.2：任何机会必须满足全部条件才能进入 ready。"""
    now = now or utcnow()
    blockers: list[GateBlocker] = []
    if opportunity.review_status != "approved":
        blockers.append(GateBlocker("OPPORTUNITY_NOT_APPROVED", "机会尚未经过人工批准"))
    if opportunity.hard_block_reason:
        blockers.append(GateBlocker("HARD_BLOCKED", f"机会命中硬性拒绝规则：{opportunity.hard_block_reason}"))
    if blacklist_entry is not None and _is_active(blacklist_entry, now) and _domain_matches(blacklist_entry.domain, domain_name):
        blockers.append(GateBlocker("DOMAIN_BLACKLISTED", f"域名在有效黑名单中：{blacklist_entry.reason_code}"))
    if opportunity.page_status == "blocked":
        blockers.append(GateBlocker("PAGE_BLOCKED", "候选页面处于访问受限/拦截状态"))
    if opportunity.free_status != "free":
        blockers.append(GateBlocker("FREE_STATUS_NOT_FREE", "免费状态尚未确认为 free"))
    if opportunity.exchange_status != "no_exchange":
        blockers.append(GateBlocker("EXCHANGE_STATUS_NOT_NO_EXCHANGE", "互链状态尚未确认为 no_exchange"))
    if opportunity.automation_policy == "prohibited":
        blockers.append(GateBlocker("AUTOMATION_PROHIBITED", "目标网站禁止自动化提交"))
    if opportunity.automation_policy not in {"allowed", "manual_only"}:
        blockers.append(GateBlocker("AUTOMATION_POLICY_NOT_CONFIRMED", "自动化政策尚未确认为允许人工辅助或仅人工"))
    if submission.submission_method == "api" or opportunity.submission_method == "api":
        blockers.append(GateBlocker("AUTO_SUBMIT_NOT_ALLOWED", "V1.0 默认禁止 API 自动提交，仅允许人工确认后手工提交"))
    verified = getattr(opportunity, "policy_verification", None) or {}
    if not has_complete_verification(verified.get("free_status"), {opportunity.free_status}):
        blockers.append(GateBlocker("FREE_STATUS_NOT_VERIFIED", "免费状态尚未经过人工核验并记录核验人、时间、证据 URL 与说明"))
    if not has_complete_verification(verified.get("exchange_status"), {opportunity.exchange_status}):
        blockers.append(GateBlocker("EXCHANGE_STATUS_NOT_VERIFIED", "无需互链状态尚未经过人工核验并记录核验人、时间、证据 URL 与说明"))
    if not has_complete_verification(verified.get("automation_policy"), {opportunity.automation_policy}):
        blockers.append(GateBlocker("AUTOMATION_POLICY_NOT_VERIFIED", "自动化政策尚未经过人工核验并记录核验人、时间、证据 URL 与说明"))
    method_values = SUBMISSION_METHOD_VERIFICATION_VALUES.get(submission.submission_method)
    method_record = verified.get("submission_method")
    if method_values is not None and (
        not has_complete_verification(method_record, method_values)
        or not isinstance(method_record, dict)
        or method_record.get("value") != opportunity.submission_method
    ):
        blockers.append(GateBlocker("SUBMISSION_METHOD_NOT_VERIFIED", "当前人工提交方式尚未经过人工核验并记录核验人、时间、证据 URL 与说明"))
    if not (submission.target_submission_url or "").strip():
        blockers.append(GateBlocker("TARGET_URL_MISSING", "尚未填写并核验目标投稿/联系入口"))
    if not (submission.subject or "").strip():
        blockers.append(GateBlocker("SUBJECT_MISSING", "申请主题不能为空"))
    if not (submission.message_body or "").strip():
        blockers.append(GateBlocker("MESSAGE_BODY_MISSING", "申请正文不能为空"))
    return blockers
