from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.discovery.service import enqueue_evaluate_job
from app.errors import AppError
from app.models import (
    AiEvaluation,
    DiscoveryRun,
    DiscoveryRunItem,
    Domain,
    Opportunity,
    PageSnapshot,
)
from app.schemas import (
    AiEvaluationOut,
    DomainOut,
    OpportunityDetailOut,
    OpportunityDiscoveryItem,
    OpportunityEvaluateQueuedResponse,
    OpportunityEvaluateRequest,
    OpportunityListResponse,
    OpportunityOut,
    PageSnapshotOut,
)

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


def _serialize_opportunity(opportunity: Opportunity, domain_name: str) -> OpportunityOut:
    return OpportunityOut(
        id=opportunity.id,
        domain_id=opportunity.domain_id,
        domain=domain_name,
        source_url=opportunity.source_url,
        normalized_url=opportunity.normalized_url,
        page_title=opportunity.page_title,
        page_description=opportunity.page_description,
        language=opportunity.language,
        category=opportunity.category,
        opportunity_type=opportunity.opportunity_type,
        discovery_source=opportunity.discovery_source,
        discovery_query=opportunity.discovery_query,
        source_evidence=opportunity.source_evidence or {},
        page_status=opportunity.page_status,
        review_status=opportunity.review_status,
        hard_block_reason=opportunity.hard_block_reason,
        quality_score=opportunity.quality_score,
        score_breakdown=opportunity.score_breakdown or {},
        risk_flags=opportunity.risk_flags or [],
        free_status=opportunity.free_status,
        exchange_status=opportunity.exchange_status,
        automation_policy=opportunity.automation_policy,
        submission_method=opportunity.submission_method,
        policy_verification=opportunity.policy_verification or {},
        reviewer_id=opportunity.reviewer_id,
        reviewed_at=opportunity.reviewed_at,
        review_note=opportunity.review_note,
        discovered_at=opportunity.discovered_at,
        created_at=opportunity.created_at,
        updated_at=opportunity.updated_at,
    )


@router.get("", summary="外链机会列表（支持筛选与分页）")
def list_opportunities(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    review_status: str | None = Query(default=None),
    discovery_source: str | None = Query(default=None),
    opportunity_type: str | None = Query(default=None),
    language: str | None = Query(default=None),
    free_status: str | None = Query(default=None),
    exchange_status: str | None = Query(default=None),
    page_status: str | None = Query(default=None),
    automation_policy: str | None = Query(default=None),
    min_score: int | None = Query(default=None, ge=0, le=100),
    max_score: int | None = Query(default=None, ge=0, le=100),
    domain: str | None = Query(default=None, max_length=253),
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> OpportunityListResponse:
    conditions = []
    if review_status:
        conditions.append(Opportunity.review_status == review_status.strip())
    if discovery_source:
        conditions.append(Opportunity.discovery_source == discovery_source.strip())
    if opportunity_type:
        conditions.append(Opportunity.opportunity_type == opportunity_type.strip())
    if language:
        conditions.append(Opportunity.language == language.strip().lower())
    if free_status:
        conditions.append(Opportunity.free_status == free_status.strip())
    if exchange_status:
        conditions.append(Opportunity.exchange_status == exchange_status.strip())
    if page_status:
        conditions.append(Opportunity.page_status == page_status.strip())
    if automation_policy:
        conditions.append(Opportunity.automation_policy == automation_policy.strip())
    if min_score is not None:
        conditions.append(Opportunity.quality_score >= min_score)
    if max_score is not None:
        conditions.append(Opportunity.quality_score <= max_score)
    if domain:
        conditions.append(func.lower(Domain.domain) == domain.strip().lower())
    if q:
        pattern = f"%{q.strip()}%"
        conditions.append(
            or_(
                Opportunity.normalized_url.ilike(pattern),
                Opportunity.page_title.ilike(pattern),
                Opportunity.page_description.ilike(pattern),
            )
        )
    base = select(Opportunity, Domain.domain).join(Domain, Domain.id == Opportunity.domain_id)
    count_stmt = select(func.count()).select_from(Opportunity).join(Domain, Domain.id == Opportunity.domain_id)
    for condition in conditions:
        base = base.where(condition)
        count_stmt = count_stmt.where(condition)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        base.order_by(Opportunity.discovered_at.desc(), Opportunity.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return OpportunityListResponse(
        items=[_serialize_opportunity(opportunity, domain_name) for opportunity, domain_name in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{opportunity_id}", summary="外链机会详情（含来源证据与发现记录）")
def get_opportunity(
    opportunity_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> OpportunityDetailOut:
    row = db.execute(
        select(Opportunity, Domain)
        .join(Domain, Domain.id == Opportunity.domain_id)
        .where(Opportunity.id == opportunity_id)
    ).first()
    if row is None:
        raise AppError(404, "OPPORTUNITY_NOT_FOUND", "外链机会不存在")
    opportunity, domain = row
    discovery_rows = db.execute(
        select(DiscoveryRunItem, DiscoveryRun)
        .join(DiscoveryRun, DiscoveryRun.id == DiscoveryRunItem.run_id)
        .where(DiscoveryRunItem.opportunity_id == opportunity_id)
        .order_by(DiscoveryRun.started_at.desc(), DiscoveryRunItem.created_at.desc())
        .limit(50)
    ).all()
    base = _serialize_opportunity(opportunity, domain.domain)
    discoveries = [
        OpportunityDiscoveryItem(
            run_id=run.id,
            provider=run.provider,
            query=run.query,
            started_at=run.started_at,
            position=item.position,
            normalized_url=item.normalized_url,
            is_new=item.is_new,
            raw_url=item.raw_url,
        )
        for item, run in discovery_rows
    ]
    evaluation_rows = db.scalars(
        select(AiEvaluation)
        .where(AiEvaluation.opportunity_id == opportunity_id)
        .order_by(AiEvaluation.created_at.desc(), AiEvaluation.id.desc())
        .limit(20)
    ).all()
    snapshot_rows = db.scalars(
        select(PageSnapshot)
        .where(PageSnapshot.opportunity_id == opportunity_id)
        .order_by(PageSnapshot.fetched_at.desc(), PageSnapshot.id.desc())
        .limit(20)
    ).all()
    evaluations = [
        AiEvaluationOut(
            id=row.id,
            provider=row.provider,
            model=row.model,
            prompt_version=row.prompt_version,
            input_hash=row.input_hash,
            status=row.status,
            confidence=float(row.confidence) if row.confidence is not None else None,
            request=row.request or {},
            response=row.response or {},
            suggestions=row.suggestions or {},
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cost_usd=float(row.cost_usd or 0),
            created_at=row.created_at,
        )
        for row in evaluation_rows
    ]
    snapshots = [PageSnapshotOut.model_validate(row) for row in snapshot_rows]
    return OpportunityDetailOut(
        **base.model_dump(),
        domain_detail=DomainOut.model_validate(domain),
        discoveries=discoveries,
        evaluations=evaluations,
        snapshots=snapshots,
    )


@router.post(
    "/{opportunity_id}/evaluate",
    status_code=202,
    response_model=OpportunityEvaluateQueuedResponse,
    summary="重新抓取并评估外链机会（入队异步任务）",
)
def request_opportunity_evaluation(
    opportunity_id: uuid.UUID,
    request: Request,
    payload: OpportunityEvaluateRequest | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(require_role("admin", "operator")),
) -> OpportunityEvaluateQueuedResponse:
    opportunity = db.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise AppError(404, "OPPORTUNITY_NOT_FOUND", "外链机会不存在")
    force_fetch = bool(payload.force_fetch) if payload else False
    job = enqueue_evaluate_job(db, settings, opportunity, priority=50, force_fetch=force_fetch)
    if job is None:
        # An active job already exists; return the latest active job id.
        from app.models import Job

        existing = db.scalar(
            select(Job)
            .where(
                Job.job_type == "fetch_evaluate_opportunity",
                Job.status.in_(("queued", "running")),
                Job.payload["opportunity_id"].astext == str(opportunity.id),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        if existing is None:
            raise AppError(409, "EVALUATION_ALREADY_QUEUED", "评估任务已在队列中")
        return OpportunityEvaluateQueuedResponse(opportunity_id=opportunity.id, job_id=existing.id, status=existing.status)
    db.flush()
    record_audit(
        db,
        action="opportunity.evaluate_requested",
        actor_id=_operator.user.id,
        actor_label=_operator.user.email,
        entity_type="opportunity",
        entity_id=str(opportunity.id),
        after={"job_id": str(job.id), "force_fetch": force_fetch},
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    return OpportunityEvaluateQueuedResponse(opportunity_id=opportunity.id, job_id=job.id, status="queued")
