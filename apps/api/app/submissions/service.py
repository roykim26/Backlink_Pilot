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
    if submission.submission_method == "api" or opportunity.submission_method == "api":
        blockers.append(GateBlocker("AUTO_SUBMIT_NOT_ALLOWED", "V1.0 默认禁止 API 自动提交，仅允许人工确认后手工提交"))
    if not (submission.target_submission_url or "").strip():
        blockers.append(GateBlocker("TARGET_URL_MISSING", "尚未填写并核验目标投稿/联系入口"))
    if not (submission.subject or "").strip():
        blockers.append(GateBlocker("SUBJECT_MISSING", "申请主题不能为空"))
    if not (submission.message_body or "").strip():
        blockers.append(GateBlocker("MESSAGE_BODY_MISSING", "申请正文不能为空"))
    return blockers
