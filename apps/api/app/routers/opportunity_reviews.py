from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import AuthContext, client_ip, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import BlacklistDomain, Domain, Opportunity, WhitelistDomain
from app.routers.opportunities import _serialize_opportunity
from app.schemas import (
    BlacklistDomainOut,
    OpportunityBlockDomainRequest,
    OpportunityOut,
    OpportunityReviewNoteRequest,
    OpportunityVerifyRequest,
    OpportunityWhitelistDomainRequest,
    WhitelistDomainOut,
)
from app.submissions.service import (
    POLICY_VERIFICATION_FIELDS,
    get_active_blacklist_entry,
    prune_stale_policy_verifications,
    utcnow,
)

router = APIRouter(prefix="/opportunities", tags=["opportunity-reviews"])
operator = require_role("admin", "operator")


def _get_opportunity_and_domain(db: Session, opportunity_id: uuid.UUID) -> tuple[Opportunity, Domain]:
    row = db.execute(
        select(Opportunity, Domain)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Opportunity.id == opportunity_id)
    ).first()
    if row is None:
        raise AppError(404, "OPPORTUNITY_NOT_FOUND", "外链机会不存在")
    return row[0], row[1]


def _review_snapshot(opportunity: Opportunity) -> dict[str, Any]:
    return {
        "review_status": opportunity.review_status,
        "reviewer_id": str(opportunity.reviewer_id) if opportunity.reviewer_id else None,
        "reviewed_at": opportunity.reviewed_at.isoformat() if opportunity.reviewed_at else None,
        "review_note": opportunity.review_note,
        "hard_block_reason": opportunity.hard_block_reason,
        "risk_flags": list(opportunity.risk_flags or []),
        "quality_score": opportunity.quality_score,
        "free_status": opportunity.free_status,
        "exchange_status": opportunity.exchange_status,
        "automation_policy": opportunity.automation_policy,
        "submission_method": opportunity.submission_method,
        "policy_verification": dict(opportunity.policy_verification or {}),
    }


def _audit(db: Session, action: str, opportunity: Opportunity, actor: AuthContext, request: Request, before=None, after=None) -> None:
    record_audit(
        db,
        action=action,
        actor_id=actor.user.id,
        actor_label=actor.user.email,
        entity_type="opportunity",
        entity_id=str(opportunity.id),
        before=before,
        after=after if after is not None else _review_snapshot(opportunity),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )


def _ensure_not_blocked(db: Session, opportunity: Opportunity, domain_name: str, now: datetime) -> None:
    if opportunity.hard_block_reason:
        raise AppError(409, "OPPORTUNITY_HARD_BLOCKED", f"机会命中硬性拒绝规则：{opportunity.hard_block_reason}")
    if get_active_blacklist_entry(db, domain_name, now) is not None:
        raise AppError(409, "DOMAIN_BLACKLISTED", "该域名在有效黑名单中，不能批准")


@router.post("/{opportunity_id}/approve", response_model=OpportunityOut, summary="人工审核通过外链机会")
def approve_opportunity(
    opportunity_id: uuid.UUID,
    request: Request,
    payload: OpportunityReviewNoteRequest | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> OpportunityOut:
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    _ensure_not_blocked(db, opportunity, domain.domain, now)
    if opportunity.page_status == "blocked":
        raise AppError(409, "PAGE_BLOCKED", "候选页面访问受限/被拦截，不能批准")
    if opportunity.review_status == "approved":
        return _serialize_opportunity(opportunity, domain.domain)
    before = _review_snapshot(opportunity)
    opportunity.review_status = "approved"
    opportunity.reviewer_id = actor.user.id
    opportunity.reviewed_at = now
    opportunity.review_note = payload.note.strip() if payload and payload.note else None
    _audit(db, "opportunity.approved", opportunity, actor, request, before)
    db.commit()
    db.refresh(opportunity)
    return _serialize_opportunity(opportunity, domain.domain)


@router.post("/{opportunity_id}/reject", response_model=OpportunityOut, summary="人工审核拒绝外链机会")
def reject_opportunity(
    opportunity_id: uuid.UUID,
    request: Request,
    payload: OpportunityReviewNoteRequest,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> OpportunityOut:
    note = (payload.note or "").strip()
    if not note:
        raise AppError(400, "REVIEW_NOTE_REQUIRED", "拒绝时必须填写审核说明")
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    before = _review_snapshot(opportunity)
    opportunity.review_status = "rejected"
    opportunity.reviewer_id = actor.user.id
    opportunity.reviewed_at = now
    opportunity.review_note = note
    _audit(db, "opportunity.rejected", opportunity, actor, request, before)
    db.commit()
    db.refresh(opportunity)
    return _serialize_opportunity(opportunity, domain.domain)


@router.post("/{opportunity_id}/needs-research", response_model=OpportunityOut, summary="标记外链机会需要进一步调研")
def needs_research_opportunity(
    opportunity_id: uuid.UUID,
    request: Request,
    payload: OpportunityReviewNoteRequest | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> OpportunityOut:
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    before = _review_snapshot(opportunity)
    opportunity.review_status = "needs_review"
    opportunity.reviewer_id = actor.user.id
    opportunity.reviewed_at = now
    opportunity.review_note = payload.note.strip() if payload and payload.note else None
    _audit(db, "opportunity.needs_research", opportunity, actor, request, before)
    db.commit()
    db.refresh(opportunity)
    return _serialize_opportunity(opportunity, domain.domain)


@router.post("/{opportunity_id}/verify", response_model=OpportunityOut, summary="人工核验免费状态/互链状态/自动化政策/申请方式")
def verify_opportunity(
    opportunity_id: uuid.UUID,
    payload: OpportunityVerifyRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> OpportunityOut:
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    if opportunity.hard_block_reason:
        raise AppError(409, "OPPORTUNITY_HARD_BLOCKED", f"机会命中硬性拒绝规则：{opportunity.hard_block_reason}")
    if get_active_blacklist_entry(db, domain.domain, now) is not None:
        raise AppError(409, "DOMAIN_BLACKLISTED", "该域名在有效黑名单中，不能核验放行")
    provided = {
        field: getattr(payload, field)
        for field in POLICY_VERIFICATION_FIELDS
        if getattr(payload, field) is not None
    }
    if not provided:
        raise AppError(400, "NO_POLICY_FIELDS", "至少需要核验一项政策字段")
    before = _review_snapshot(opportunity)
    note = payload.note.strip()
    for field, value in provided.items():
        setattr(opportunity, field, value)
    verification = dict(opportunity.policy_verification or {})
    for field in provided:
        verification[field] = {
            "value": getattr(opportunity, field),
            "verified_by": str(actor.user.id),
            "verified_at": now.isoformat(),
            "evidence_url": payload.evidence_url,
            "evidence_note": note,
        }
    opportunity.policy_verification = verification
    prune_stale_policy_verifications(opportunity)
    _audit(
        db,
        "opportunity.verified",
        opportunity,
        actor,
        request,
        before,
        {
            **_review_snapshot(opportunity),
            "verification_note": note,
            "evidence_url": payload.evidence_url,
        },
    )
    db.commit()
    db.refresh(opportunity)
    return _serialize_opportunity(opportunity, domain.domain)


@router.post("/{opportunity_id}/block-domain", status_code=201, response_model=BlacklistDomainOut, summary="将该机会域名加入黑名单并拒绝该机会")
def block_opportunity_domain(
    opportunity_id: uuid.UUID,
    payload: OpportunityBlockDomainRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> BlacklistDomainOut:
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    if payload.expires_at is not None and payload.expires_at <= now:
        raise AppError(400, "INVALID_EXPIRES_AT", "黑名单过期时间必须晚于当前时间")
    entry = get_active_blacklist_entry(db, domain.domain, now)
    before = _review_snapshot(opportunity)
    if entry is None:
        entry = BlacklistDomain(
            domain=domain.domain.lower(),
            reason_code=payload.reason_code,
            reason_note=(payload.reason_note or payload.note or "").strip() or None,
            created_by=actor.user.id,
            expires_at=payload.expires_at,
        )
        db.add(entry)
        db.flush()
        action = "blacklist.domain_added"
    else:
        entry.reason_code = payload.reason_code
        if payload.reason_note is not None:
            entry.reason_note = payload.reason_note.strip() or None
        if payload.expires_at is not None:
            entry.expires_at = payload.expires_at
        action = "blacklist.domain_updated"
    flags = list(opportunity.risk_flags or [])
    for flag in ("BLACKLISTED", payload.reason_code):
        if flag not in flags:
            flags.append(flag)
    opportunity.risk_flags = flags
    opportunity.review_status = "rejected"
    opportunity.reviewer_id = actor.user.id
    opportunity.reviewed_at = now
    opportunity.review_note = (payload.note or payload.reason_note or "").strip() or None
    opportunity.hard_block_reason = payload.reason_code
    opportunity.quality_score = 0
    record_audit(
        db,
        action=action,
        actor_id=actor.user.id,
        actor_label=actor.user.email,
        entity_type="blacklist_domain",
        entity_id=str(entry.id),
        after={"domain": entry.domain, "reason_code": entry.reason_code, "reason_note": entry.reason_note, "source_opportunity_id": str(opportunity.id)},
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    _audit(db, "opportunity.domain_blocked", opportunity, actor, request, before)
    db.commit()
    db.refresh(entry)
    return BlacklistDomainOut.model_validate(entry)


@router.post("/{opportunity_id}/whitelist-domain", status_code=201, response_model=WhitelistDomainOut, summary="将该机会域名加入白名单（白名单不能绕过硬性规则）")
def whitelist_opportunity_domain(
    opportunity_id: uuid.UUID,
    payload: OpportunityWhitelistDomainRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> WhitelistDomainOut:
    opportunity, domain = _get_opportunity_and_domain(db, opportunity_id)
    now = utcnow()
    if payload.expires_at is not None and payload.expires_at <= now:
        raise AppError(400, "INVALID_EXPIRES_AT", "白名单过期时间必须晚于当前时间")
    existing = db.scalar(select(WhitelistDomain).where(WhitelistDomain.domain == domain.domain.lower()))
    if existing is not None:
        raise AppError(409, "WHITELIST_DOMAIN_EXISTS", "该域名已在白名单中")
    entry = WhitelistDomain(
        domain=domain.domain.lower(),
        reason_code=payload.reason_code,
        reason_note=payload.reason_note,
        created_by=actor.user.id,
        expires_at=payload.expires_at,
    )
    db.add(entry)
    db.flush()
    record_audit(
        db,
        action="whitelist.domain_added",
        actor_id=actor.user.id,
        actor_label=actor.user.email,
        entity_type="whitelist_domain",
        entity_id=str(entry.id),
        after={"domain": entry.domain, "reason_code": entry.reason_code, "reason_note": entry.reason_note, "source_opportunity_id": str(opportunity.id)},
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    _audit(db, "opportunity.domain_whitelisted", opportunity, actor, request, after={**_review_snapshot(opportunity), "whitelisted_domain": entry.domain})
    db.commit()
    db.refresh(entry)
    return WhitelistDomainOut.model_validate(entry)
