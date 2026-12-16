from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import Domain, Opportunity, Submission, SubmissionRevision
from app.routers.opportunities import _serialize_opportunity
from app.schemas import (
    SubmissionApproveRequest,
    SubmissionCreateRequest,
    SubmissionDetailOut,
    SubmissionListResponse,
    SubmissionMarkSubmittedRequest,
    SubmissionOut,
    SubmissionReadyRequest,
    SubmissionRecordResponseRequest,
    SubmissionRevisionOut,
    SubmissionUpdateRequest,
)
from app.submissions.service import (
    ACTIVE_SUBMISSION_STATUSES,
    EDITABLE_SUBMISSION_STATUSES,
    MANUAL_SUBMISSION_METHODS,
    SUBMISSION_METHOD_MAP,
    evaluate_ready_gate,
    get_active_blacklist_entry,
    utcnow,
)
from app.submissions.template_registry import default_language, render_draft

router = APIRouter(prefix="/submissions", tags=["submissions"])
operator = require_role("admin", "operator")


def _submission_snapshot(submission: Submission) -> dict[str, Any]:
    return {
        "submission_status": submission.submission_status,
        "submission_method": submission.submission_method,
        "target_submission_url": submission.target_submission_url,
        "contact_name": submission.contact_name,
        "contact_email": submission.contact_email,
        "subject": submission.subject,
        "message_body": submission.message_body,
        "language": submission.language,
        "approved_by": str(submission.approved_by) if submission.approved_by else None,
        "approved_at": submission.approved_at.isoformat() if submission.approved_at else None,
        "submitted_by": str(submission.submitted_by) if submission.submitted_by else None,
        "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
        "follow_up_at": submission.follow_up_at.isoformat() if submission.follow_up_at else None,
        "response_status": submission.response_status,
        "response_note": submission.response_note,
        "evidence_urls": list(submission.evidence_urls or []),
        "execution_note": submission.execution_note,
        "template_version": submission.template_version,
        "model_version": submission.model_version,
    }


def _audit(db: Session, action: str, submission: Submission, actor: AuthContext, request: Request, before=None, after=None) -> None:
    record_audit(
        db,
        action=action,
        actor_id=actor.user.id,
        actor_label=actor.user.email,
        entity_type="submission",
        entity_id=str(submission.id),
        before=before,
        after=after if after is not None else _submission_snapshot(submission),
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )


def _load(db: Session, submission_id: uuid.UUID) -> tuple[Submission, Opportunity, Domain]:
    row = db.execute(
        select(Submission, Opportunity, Domain)
        .join(Opportunity, Opportunity.id == Submission.opportunity_id)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Submission.id == submission_id)
    ).first()
    if row is None:
        raise AppError(404, "SUBMISSION_NOT_FOUND", "外链申请不存在")
    return row[0], row[1], row[2]


def _serialize(submission: Submission, opportunity: Opportunity, domain: Domain) -> SubmissionOut:
    return SubmissionOut(
        id=submission.id,
        opportunity_id=submission.opportunity_id,
        domain=domain.domain,
        opportunity_url=opportunity.normalized_url,
        opportunity_title=opportunity.page_title,
        submission_status=submission.submission_status,
        submission_method=submission.submission_method,
        target_submission_url=submission.target_submission_url,
        contact_name=submission.contact_name,
        contact_email=submission.contact_email,
        subject=submission.subject,
        message_body=submission.message_body,
        language=submission.language,
        approved_by=submission.approved_by,
        approved_at=submission.approved_at,
        submitted_by=submission.submitted_by,
        submitted_at=submission.submitted_at,
        follow_up_at=submission.follow_up_at,
        response_status=submission.response_status,
        response_note=submission.response_note,
        evidence_urls=list(submission.evidence_urls or []),
        execution_note=submission.execution_note,
        template_version=submission.template_version,
        model_version=submission.model_version,
        form_fields=list(submission.form_fields or []),
        created_at=submission.created_at,
        updated_at=submission.updated_at,
    )


def _add_revision(db: Session, submission: Submission, editor_id, change_note: str | None) -> SubmissionRevision:
    current = db.scalar(
        select(func.coalesce(func.max(SubmissionRevision.version), 0)).where(SubmissionRevision.submission_id == submission.id)
    )
    revision = SubmissionRevision(
        submission_id=submission.id,
        version=int(current or 0) + 1,
        subject=submission.subject,
        message_body=submission.message_body,
        edited_by=editor_id,
        change_note=change_note,
    )
    db.add(revision)
    return revision


def _sync_contact_form_fields(submission: Submission) -> None:
    fields = [dict(item) if isinstance(item, dict) else item for item in (submission.form_fields or [])]
    for item in fields:
        if not isinstance(item, dict):
            continue
        if item.get("key") == "contact_name":
            item["value"] = submission.contact_name
            item["auto_filled"] = False
        elif item.get("key") == "contact_email":
            item["value"] = submission.contact_email
            item["auto_filled"] = False
    submission.form_fields = fields


def _gate_blockers(db: Session, opportunity: Opportunity, domain: Domain, submission: Submission):
    now = utcnow()
    blacklist = get_active_blacklist_entry(db, domain.domain, now)
    return evaluate_ready_gate(opportunity, domain.domain, submission, blacklist_entry=blacklist, now=now)


def _raise_gate(blockers) -> None:
    if blockers:
        raise AppError(
            409,
            "READY_GATE_BLOCKED",
            "申请未满足进入待批准/批准的条件",
            {"blockers": [blocker.to_dict() for blocker in blockers]},
        )


@router.get("", response_model=SubmissionListResponse, summary="外链申请列表")
def list_submissions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    opportunity_id: uuid.UUID | None = Query(default=None),
    response_status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> SubmissionListResponse:
    conditions = []
    if status:
        conditions.append(Submission.submission_status == status.strip())
    if opportunity_id:
        conditions.append(Submission.opportunity_id == opportunity_id)
    if response_status:
        conditions.append(Submission.response_status == response_status.strip())
    count_stmt = select(func.count()).select_from(Submission)
    base = select(Submission, Opportunity, Domain).join(Opportunity, Opportunity.id == Submission.opportunity_id).join(Domain, Domain.id == Opportunity.domain_id)
    for condition in conditions:
        count_stmt = count_stmt.where(condition)
        base = base.where(condition)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        base.order_by(Submission.created_at.desc(), Submission.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return SubmissionListResponse(
        items=[_serialize(submission, opportunity, domain) for submission, opportunity, domain in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("", status_code=201, response_model=SubmissionDetailOut, summary="为已批准的机会生成申请草稿（不自动发送）")
def create_submission(
    payload: SubmissionCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    row = db.execute(
        select(Opportunity, Domain)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Opportunity.id == payload.opportunity_id)
    ).first()
    if row is None:
        raise AppError(404, "OPPORTUNITY_NOT_FOUND", "外链机会不存在")
    opportunity, domain = row
    if opportunity.review_status != "approved":
        raise AppError(409, "OPPORTUNITY_NOT_APPROVED", "机会必须经人工审核通过后才能生成申请草稿")
    if opportunity.hard_block_reason:
        raise AppError(409, "OPPORTUNITY_HARD_BLOCKED", f"机会命中硬性拒绝规则：{opportunity.hard_block_reason}")
    if get_active_blacklist_entry(db, domain.domain, utcnow()) is not None:
        raise AppError(409, "DOMAIN_BLACKLISTED", "该域名在有效黑名单中，不能生成申请")
    active = db.scalar(
        select(Submission).where(
            Submission.opportunity_id == opportunity.id,
            Submission.submission_status.in_(ACTIVE_SUBMISSION_STATUSES),
        )
    )
    if active is not None:
        raise AppError(409, "ACTIVE_SUBMISSION_EXISTS", "该机会已有进行中的申请草稿/记录", {"submission_id": str(active.id)})
    language = payload.language or default_language(opportunity.language)
    if payload.submission_method:
        method = payload.submission_method
    elif opportunity.submission_method in SUBMISSION_METHOD_MAP:
        method = SUBMISSION_METHOD_MAP[opportunity.submission_method]
    else:
        method = "form_manual"
    draft = render_draft(language, page_title=opportunity.page_title, domain=domain.domain, url=opportunity.normalized_url)
    submission = Submission(
        opportunity_id=opportunity.id,
        submission_status="draft",
        submission_method=method,
        target_submission_url=payload.target_submission_url,
        contact_name=payload.contact_name,
        contact_email=payload.contact_email,
        subject=draft.subject,
        message_body=draft.message_body,
        language=draft.language,
        follow_up_at=payload.follow_up_at,
        template_version=draft.template_version,
        model_version=draft.model_version,
        form_fields=draft.form_fields,
    )
    db.add(submission)
    db.flush()
    _sync_contact_form_fields(submission)
    revision = _add_revision(db, submission, actor.user.id, f"initial draft from {draft.template_version}")
    _audit(db, "submission.created", submission, actor, request, after={**_submission_snapshot(submission), "revision_version": revision.version, "template_version": draft.template_version, "model_version": draft.model_version})
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)


def _detail(db: Session, submission: Submission, opportunity: Opportunity, domain: Domain) -> SubmissionDetailOut:
    revisions = db.scalars(
        select(SubmissionRevision)
        .where(SubmissionRevision.submission_id == submission.id)
        .order_by(SubmissionRevision.version.desc(), SubmissionRevision.created_at.desc())
    ).all()
    base = _serialize(submission, opportunity, domain)
    return SubmissionDetailOut(
        **base.model_dump(),
        opportunity=_serialize_opportunity(opportunity, domain.domain),
        revisions=[SubmissionRevisionOut.model_validate(row) for row in revisions],
    )


@router.get("/{submission_id}", response_model=SubmissionDetailOut, summary="外链申请详情（含历史修订）")
def get_submission(
    submission_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    return _detail(db, submission, opportunity, domain)


@router.patch("/{submission_id}", response_model=SubmissionDetailOut, summary="人工编辑申请草稿并保存修订")
def update_submission(
    submission_id: uuid.UUID,
    payload: SubmissionUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    if submission.submission_status not in EDITABLE_SUBMISSION_STATUSES:
        raise AppError(409, "SUBMISSION_NOT_EDITABLE", "只有草稿或待批准状态的申请可以编辑")
    before = _submission_snapshot(submission)
    data = payload.model_dump(exclude_unset=True)
    changed: list[str] = []
    if data.get("subject") is not None and data["subject"] != submission.subject:
        submission.subject = data["subject"]
        changed.append("subject")
    if data.get("message_body") is not None and data["message_body"] != submission.message_body:
        submission.message_body = data["message_body"]
        changed.append("message_body")
    if data.get("submission_method") is not None and data["submission_method"] != submission.submission_method:
        submission.submission_method = data["submission_method"]
        changed.append("submission_method")
    if "target_submission_url" in data and data["target_submission_url"] != submission.target_submission_url:
        submission.target_submission_url = data["target_submission_url"]
        changed.append("target_submission_url")
    if "contact_name" in data and data["contact_name"] != submission.contact_name:
        submission.contact_name = data["contact_name"]
        changed.append("contact_name")
    if "contact_email" in data and data["contact_email"] != submission.contact_email:
        submission.contact_email = data["contact_email"]
        changed.append("contact_email")
    if "follow_up_at" in data and data["follow_up_at"] != submission.follow_up_at:
        submission.follow_up_at = data["follow_up_at"]
        changed.append("follow_up_at")
    if not changed:
        return _detail(db, submission, opportunity, domain)
    if submission.submission_status == "ready":
        submission.submission_status = "draft"
        submission.approved_by = None
        submission.approved_at = None
        changed.append("submission_status")
        changed.append("approved_reset")
    _sync_contact_form_fields(submission)
    revision = _add_revision(db, submission, actor.user.id, data.get("change_note") or "manual edit")
    _audit(
        db,
        "submission.updated",
        submission,
        actor,
        request,
        before,
        {**_submission_snapshot(submission), "changed_fields": sorted(set(changed)), "revision_version": revision.version},
    )
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)


@router.post("/{submission_id}/ready", response_model=SubmissionDetailOut, summary="提交待批准（须满足全部 ready 门禁条件）")
def mark_submission_ready(
    submission_id: uuid.UUID,
    payload: SubmissionReadyRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    if submission.submission_status == "ready":
        return _detail(db, submission, opportunity, domain)
    if submission.submission_status != "draft":
        raise AppError(409, "INVALID_SUBMISSION_STATUS", "只有草稿可以提交待批准")
    missing_flags = [
        name
        for name, value in (
            ("content_reviewed", payload.content_reviewed),
            ("target_entry_verified", payload.target_entry_verified),
            ("free_verified_confirmed", payload.free_verified_confirmed),
            ("no_exchange_verified_confirmed", payload.no_exchange_verified_confirmed),
            ("manual_method_confirmed", payload.manual_method_confirmed),
        )
        if not value
    ]
    if missing_flags:
        raise AppError(
            400,
            "READY_CONFIRMATION_REQUIRED",
            "提交待批准前必须逐项确认内容审核、入口核验、已核实免费、已核实无需互链与已核实当前人工提交方式",
            {"missing": missing_flags},
        )
    blockers = _gate_blockers(db, opportunity, domain, submission)
    _raise_gate(blockers)
    before = _submission_snapshot(submission)
    submission.submission_status = "ready"
    _audit(
        db,
        "submission.marked_ready",
        submission,
        actor,
        request,
        before,
        {
            **_submission_snapshot(submission),
            "confirmations": {
                "content_reviewed": True,
                "target_entry_verified": True,
                "free_verified_confirmed": True,
                "no_exchange_verified_confirmed": True,
                "manual_method_confirmed": True,
            },
            "note": payload.note,
        },
    )
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)


@router.post("/{submission_id}/approve", response_model=SubmissionDetailOut, summary="人工批准申请（待批准 → 已批准）")
def approve_submission(
    submission_id: uuid.UUID,
    payload: SubmissionApproveRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    if submission.submission_status != "ready":
        raise AppError(409, "INVALID_SUBMISSION_STATUS", "只有待批准状态的申请可以批准")
    if not payload.confirm_rules:
        raise AppError(400, "APPROVAL_CONFIRMATION_REQUIRED", "批准前必须再次确认网站规则（confirm_rules=true）")
    blockers = _gate_blockers(db, opportunity, domain, submission)
    _raise_gate(blockers)
    if submission.approved_by and submission.approved_at:
        return _detail(db, submission, opportunity, domain)
    before = _submission_snapshot(submission)
    now = utcnow()
    submission.approved_by = actor.user.id
    submission.approved_at = now
    _audit(db, "submission.approved", submission, actor, request, before, {**_submission_snapshot(submission), "note": payload.note})
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)


@router.post("/{submission_id}/mark-submitted", response_model=SubmissionDetailOut, summary="记录人工提交（须人工确认并填写证据）")
def mark_submission_submitted(
    submission_id: uuid.UUID,
    payload: SubmissionMarkSubmittedRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    if submission.submission_status != "ready":
        raise AppError(409, "INVALID_SUBMISSION_STATUS", "只有已批准的待提交申请可以标记为已提交")
    if not submission.approved_by or not submission.approved_at:
        raise AppError(409, "SUBMISSION_NOT_APPROVED", "申请尚未经人工批准，不能标记为已提交")
    if submission.submission_method not in MANUAL_SUBMISSION_METHODS:
        raise AppError(409, "AUTO_SUBMIT_NOT_ALLOWED", "V1.0 仅支持人工确认后的手工提交")
    if not payload.operator_confirmed:
        raise AppError(400, "OPERATOR_CONFIRMATION_REQUIRED", "必须由操作人确认已完成人工提交（operator_confirmed=true）")
    if not payload.evidence_urls and not payload.execution_note:
        raise AppError(400, "SUBMISSION_EVIDENCE_REQUIRED", "标记已提交必须提供提交证据 URL 或执行说明")
    blockers = _gate_blockers(db, opportunity, domain, submission)
    _raise_gate(blockers)
    before = _submission_snapshot(submission)
    now = utcnow()
    submission.submission_status = "submitted"
    submission.submitted_by = actor.user.id
    submission.submitted_at = payload.submitted_at or now
    submission.evidence_urls = list(payload.evidence_urls)
    submission.execution_note = payload.execution_note
    _audit(db, "submission.marked_submitted", submission, actor, request, before, {**_submission_snapshot(submission), "operator_confirmed": True})
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)


@router.post("/{submission_id}/record-response", response_model=SubmissionDetailOut, summary="记录第三方反馈")
def record_submission_response(
    submission_id: uuid.UUID,
    payload: SubmissionRecordResponseRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    actor: AuthContext = Depends(operator),
) -> SubmissionDetailOut:
    submission, opportunity, domain = _load(db, submission_id)
    if submission.submission_status not in ("submitted", "pending", "accepted", "rejected"):
        raise AppError(409, "INVALID_SUBMISSION_STATUS", "只有已提交/待反馈/已接受/已拒绝的申请可以记录反馈")
    before = _submission_snapshot(submission)
    next_status = {
        "replied": "pending",
        "needs_info": "pending",
        "accepted": "accepted",
        "rejected": "rejected",
    }[payload.response_status]
    submission.submission_status = next_status
    submission.response_status = payload.response_status
    submission.response_note = payload.response_note
    if payload.follow_up_at is not None:
        submission.follow_up_at = payload.follow_up_at
    _audit(db, "submission.response_recorded", submission, actor, request, before)
    db.commit()
    db.refresh(submission)
    return _detail(db, submission, opportunity, domain)
