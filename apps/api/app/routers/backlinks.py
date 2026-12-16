from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.errors import AppError
from app.models import Backlink, Domain, Job, LinkCheck, Opportunity, Submission
from app.schemas import (
    BacklinkCheckQueuedResponse,
    BacklinkCreateRequest,
    BacklinkListResponse,
    BacklinkOut,
    LinkCheckListResponse,
    LinkCheckOut,
)
from app.verification.service import CANONICAL_MISMATCH_RISK_FLAG, is_canonical_mismatch, normalize_link_target

router = APIRouter(prefix="/backlinks", tags=["backlinks"])
operator = require_role("admin", "operator")


def _latest_successful_final_urls(db: Session, backlink_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Return the latest successful check's final URL for each backlink."""
    if not backlink_ids:
        return {}
    rows = db.execute(
        select(LinkCheck.backlink_id, LinkCheck.final_url)
        .where(LinkCheck.backlink_id.in_(backlink_ids), LinkCheck.fetch_status == "success")
        .order_by(LinkCheck.backlink_id, LinkCheck.checked_at.desc(), LinkCheck.id.desc())
    ).all()
    result: dict[uuid.UUID, str] = {}
    for backlink_id, final_url in rows:
        if backlink_id not in result and final_url:
            result[backlink_id] = final_url
    return result


def _serialize(
    backlink: Backlink,
    *,
    domain: str | None = None,
    opportunity_url: str | None = None,
    opportunity_title: str | None = None,
    final_url: str | None = None,
) -> BacklinkOut:
    data = BacklinkOut.model_validate(backlink)
    data.domain = domain
    data.opportunity_url = opportunity_url
    data.opportunity_title = opportunity_title
    data.risk_flags = (
        [CANONICAL_MISMATCH_RISK_FLAG]
        if is_canonical_mismatch(final_url or backlink.referring_page_url, backlink.canonical_url)
        else []
    )
    return data


def _active_check_job(db: Session, backlink_id: uuid.UUID) -> Job | None:
    return db.scalar(
        select(Job)
        .where(
            Job.job_type == "check_link",
            Job.status.in_(("queued", "running")),
            Job.payload["backlink_id"].astext == str(backlink_id),
        )
        .order_by(Job.created_at.desc())
        .limit(1)
    )


@router.get("", summary="外链台账列表（支持筛选与分页）")
def list_backlinks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    link_status: str | None = Query(default=None),
    indexability: str | None = Query(default=None),
    opportunity_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> BacklinkListResponse:
    conditions = []
    if link_status:
        conditions.append(Backlink.link_status == link_status.strip())
    if indexability:
        conditions.append(Backlink.indexability == indexability.strip())
    if opportunity_id:
        conditions.append(Backlink.opportunity_id == opportunity_id)
    if q:
        pattern = f"%{q.strip()}%"
        conditions.append(
            or_(
                Backlink.referring_page_url.ilike(pattern),
                Backlink.target_url.ilike(pattern),
                Backlink.anchor_text.ilike(pattern),
            )
        )
    base = (
        select(Backlink, Domain.domain, Opportunity.normalized_url, Opportunity.page_title)
        .join(Opportunity, Opportunity.id == Backlink.opportunity_id)
        .join(Domain, Domain.id == Opportunity.domain_id)
    )
    count_stmt = (
        select(func.count())
        .select_from(Backlink)
        .join(Opportunity, Opportunity.id == Backlink.opportunity_id)
    )
    for condition in conditions:
        base = base.where(condition)
        count_stmt = count_stmt.where(condition)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        base.order_by(Backlink.created_at.desc(), Backlink.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    final_urls = _latest_successful_final_urls(db, [backlink.id for backlink, *_ in rows])
    return BacklinkListResponse(
        items=[
            _serialize(
                backlink,
                domain=domain_name,
                opportunity_url=opp_url,
                opportunity_title=opp_title,
                final_url=final_urls.get(backlink.id),
            )
            for backlink, domain_name, opp_url, opp_title in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("", status_code=201, response_model=BacklinkOut, summary="人工登记已获得的外链")
def create_backlink(
    payload: BacklinkCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> BacklinkOut:
    row = db.execute(
        select(Opportunity, Domain.domain)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Opportunity.id == payload.opportunity_id)
    ).first()
    if row is None:
        raise AppError(404, "OPPORTUNITY_NOT_FOUND", "外链机会不存在")
    opportunity, domain_name = row
    if payload.submission_id is not None:
        submission = db.get(Submission, payload.submission_id)
        if submission is None:
            raise AppError(404, "SUBMISSION_NOT_FOUND", "外链申请不存在")
        if submission.opportunity_id != opportunity.id:
            raise AppError(400, "SUBMISSION_OPPORTUNITY_MISMATCH", "申请不属于该外链机会")
    ref_norm = normalize_link_target(payload.referring_page_url)
    target_norm = normalize_link_target(payload.target_url)
    existing = db.scalars(select(Backlink).where(Backlink.opportunity_id == opportunity.id)).all()
    for item in existing:
        if normalize_link_target(item.referring_page_url) == ref_norm and normalize_link_target(item.target_url) == target_norm:
            raise AppError(409, "BACKLINK_ALREADY_EXISTS", "该机会下已登记相同的来源页与目标链接")
    backlink = Backlink(
        opportunity_id=opportunity.id,
        submission_id=payload.submission_id,
        referring_page_url=payload.referring_page_url,
        target_url=payload.target_url,
        anchor_text=payload.anchor_text,
        rel_values=payload.rel_values or [],
        notes=payload.notes,
        link_status="uncertain",
        indexability="unknown",
    )
    db.add(backlink)
    db.flush()
    record_audit(
        db,
        action="backlink.created",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="backlink",
        entity_id=str(backlink.id),
        after={
            "opportunity_id": str(backlink.opportunity_id),
            "submission_id": str(backlink.submission_id) if backlink.submission_id else None,
            "referring_page_url": backlink.referring_page_url,
            "target_url": backlink.target_url,
            "anchor_text": backlink.anchor_text,
            "rel_values": backlink.rel_values,
        },
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(backlink)
    return _serialize(backlink, domain=domain_name, opportunity_url=opportunity.normalized_url, opportunity_title=opportunity.page_title)


@router.get("/{backlink_id}", response_model=BacklinkOut, summary="外链详情（含机会域名与标题）")
def get_backlink(
    backlink_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> BacklinkOut:
    row = db.execute(
        select(Backlink, Domain.domain, Opportunity.normalized_url, Opportunity.page_title)
        .join(Opportunity, Opportunity.id == Backlink.opportunity_id)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Backlink.id == backlink_id)
    ).first()
    if row is None:
        raise AppError(404, "BACKLINK_NOT_FOUND", "外链记录不存在")
    backlink, domain_name, opp_url, opp_title = row
    final_url = _latest_successful_final_urls(db, [backlink.id]).get(backlink.id)
    return _serialize(
        backlink,
        domain=domain_name,
        opportunity_url=opp_url,
        opportunity_title=opp_title,
        final_url=final_url,
    )


@router.post("/{backlink_id}/check", status_code=202, response_model=BacklinkCheckQueuedResponse, summary="触发外链验证（入队异步任务，重复请求幂等）")
def request_backlink_check(
    backlink_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> BacklinkCheckQueuedResponse:
    backlink = db.get(Backlink, backlink_id)
    if backlink is None:
        raise AppError(404, "BACKLINK_NOT_FOUND", "外链记录不存在")
    existing = _active_check_job(db, backlink.id)
    if existing is not None:
        return BacklinkCheckQueuedResponse(backlink_id=backlink.id, job_id=existing.id, status=existing.status)
    job = Job(
        job_type="check_link",
        payload={"backlink_id": str(backlink.id), "requested_by": _operator.user.email},
        status="queued",
        priority=50,
        max_attempts=settings.job_max_attempts,
    )
    db.add(job)
    db.flush()
    record_audit(
        db,
        action="backlink.check_requested",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="backlink",
        entity_id=str(backlink.id),
        after={"job_id": str(job.id)},
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(job)
    return BacklinkCheckQueuedResponse(backlink_id=backlink.id, job_id=job.id, status=job.status)


@router.get("/{backlink_id}/checks", summary="外链验证历史（只增不改，倒序）")
def list_backlink_checks(
    backlink_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> LinkCheckListResponse:
    if db.get(Backlink, backlink_id) is None:
        raise AppError(404, "BACKLINK_NOT_FOUND", "外链记录不存在")
    total = int(
        db.scalar(select(func.count()).select_from(LinkCheck).where(LinkCheck.backlink_id == backlink_id)) or 0
    )
    rows = db.scalars(
        select(LinkCheck)
        .where(LinkCheck.backlink_id == backlink_id)
        .order_by(LinkCheck.checked_at.desc(), LinkCheck.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return LinkCheckListResponse(
        items=[LinkCheckOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )
