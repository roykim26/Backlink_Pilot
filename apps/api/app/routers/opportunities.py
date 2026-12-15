from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import AuthContext, get_current_auth
from app.errors import AppError
from app.models import DiscoveryRun, DiscoveryRunItem, Domain, Opportunity
from app.schemas import (
    DomainOut,
    OpportunityDetailOut,
    OpportunityDiscoveryItem,
    OpportunityListResponse,
    OpportunityOut,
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
    return OpportunityDetailOut(
        **base.model_dump(),
        domain_detail=DomainOut.model_validate(domain),
        discoveries=discoveries,
    )
