from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, client_ip, get_current_auth, request_id_of, require_csrf, require_role
from app.discovery.providers.base import ProviderError
from app.discovery.service import check_search_allowed, parse_url_list, resolve_provider_detail, utcnow
from app.errors import AppError
from app.models import DiscoveryRun, Job, Keyword
from app.schemas import (
    DiscoveryRunCreateRequest,
    DiscoveryRunListResponse,
    DiscoveryRunOut,
)

router = APIRouter(prefix="/discovery-runs", tags=["discovery"])
operator = require_role("admin", "operator")


def serialize_run(run: DiscoveryRun) -> DiscoveryRunOut:
    metadata = run.run_metadata or {}
    request = metadata.get("request") if isinstance(metadata.get("request"), dict) else {}
    feeds = metadata.get("feeds")
    warnings = None
    provider_metadata = metadata.get("provider_metadata")
    if isinstance(provider_metadata, dict) and isinstance(provider_metadata.get("warnings"), list):
        warnings = provider_metadata["warnings"]
    billing = metadata.get("billing") if isinstance(metadata.get("billing"), dict) else None
    external_request_count = int(
        metadata.get("external_request_count")
        or (billing or {}).get("external_request_count")
        or 0
    )
    return DiscoveryRunOut(
        id=run.id,
        provider=run.provider,
        provider_detail=str(metadata.get("provider_detail") or run.provider),
        query=run.query,
        language=run.language,
        country_code=run.country_code,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        found_count=run.found_count,
        new_count=run.new_count,
        duplicate_count=run.duplicate_count,
        error_message=run.error_message,
        keyword_id=metadata.get("keyword_id"),
        truncated_count=int(metadata.get("truncated_count") or 0),
        invalid_count=int(metadata.get("invalid_count") or 0),
        feeds=feeds if isinstance(feeds, list) else None,
        warnings=warnings,
        external_request_count=external_request_count,
        attempt_count=int((billing or {}).get("attempts") or 0),
        successful_request_count=int((billing or {}).get("successful_request_count") or 0),
        billed_request_count=int((billing or {}).get("billed_request_count") or 0),
        billing_rule=(billing or {}).get("billing_rule"),
        billing=billing,
    )


def _resolve_keyword(db: Session, keyword_id: uuid.UUID) -> Keyword:
    keyword = db.get(Keyword, keyword_id)
    if keyword is None:
        raise AppError(404, "KEYWORD_NOT_FOUND", "关键词不存在")
    if not keyword.enabled:
        raise AppError(400, "KEYWORD_DISABLED", "关键词已停用，不能发起发现任务")
    return keyword


@router.post("", status_code=202, summary="发起发现任务（种子 / CSV / RSS / 搜索 API）")
def create_discovery_run(
    payload: DiscoveryRunCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(require_csrf),
    _operator: AuthContext = Depends(operator),
) -> DiscoveryRunOut:
    keyword = _resolve_keyword(db, payload.keyword_id) if payload.keyword_id else None
    provider_kind = payload.provider
    provider_detail = resolve_provider_detail(provider_kind, settings)

    query = payload.query or (keyword.keyword if keyword else None)
    language = payload.language or (keyword.language if keyword else None) or "ja"
    country_code = payload.country_code or (keyword.country_code if keyword else None) or (
        "JP" if language == "ja" else None
    )
    category = keyword.category if keyword else None

    request_spec: dict = {
        "provider": provider_kind,
        "query": query,
        "language": language,
        "country_code": country_code,
        "category": category,
        "keyword_id": str(keyword.id) if keyword else None,
        "max_items": min(
            payload.max_items or settings.discovery_max_items_per_run,
            settings.discovery_max_items_per_run,
        ),
    }

    if provider_kind == "seed":
        if not settings.seed_enabled:
            raise AppError(400, "PROVIDER_DISABLED", "Seed 导入源未启用（SEED_ENABLED=false）")
        urls = payload.seed_urls or parse_url_list(settings.seed_urls)
        if not urls:
            raise AppError(400, "PROVIDER_CONFIG_ERROR", "种子 URL 列表为空：请在请求中提供 seed_urls 或配置 SEED_URLS")
        request_spec["seed_urls"] = urls
    elif provider_kind == "csv":
        if not settings.csv_enabled:
            raise AppError(400, "PROVIDER_DISABLED", "CSV 导入源未启用（CSV_ENABLED=false）")
        if not payload.csv_content or not payload.csv_content.strip():
            raise AppError(400, "CSV_CONTENT_REQUIRED", "CSV 导入必须提供 csv_content")
        if len(payload.csv_content) > settings.discovery_csv_max_chars:
            raise AppError(400, "CSV_TOO_LARGE", f"CSV 内容超过上限（{settings.discovery_csv_max_chars} 字符）")
        request_spec["csv_content"] = payload.csv_content
    elif provider_kind == "rss":
        if not settings.rss_enabled:
            raise AppError(400, "PROVIDER_DISABLED", "RSS 导入源未启用（RSS_ENABLED=false）")
        urls = payload.feed_urls or parse_url_list(settings.rss_feed_urls)
        if not urls:
            raise AppError(400, "PROVIDER_CONFIG_ERROR", "RSS 源列表为空：请在请求中提供 feed_urls 或配置 RSS_FEED_URLS")
        if not query:
            raise AppError(400, "QUERY_REQUIRED", "RSS 发现需要 query（或指定带关键词的 keyword_id）用于相关性过滤")
        request_spec["feed_urls"] = urls
    elif provider_kind == "search_api":
        if not query:
            raise AppError(400, "QUERY_REQUIRED", "搜索 API 发现需要 query（或指定带关键词的 keyword_id）")
        try:
            check_search_allowed(db, settings, provider_detail)
        except ProviderError as exc:
            status_code = 429 if exc.code.endswith("LIMIT_REACHED") or exc.code == "EXTERNAL_API_BUDGET_EXCEEDED" else 400
            raise AppError(status_code, exc.code, exc.message)
    else:  # pragma: no cover - schema Literal guards this
        raise AppError(400, "INVALID_PROVIDER", "不支持的发现来源")

    now = utcnow()
    run = DiscoveryRun(
        provider=provider_kind,
        query=query,
        language=language,
        country_code=country_code,
        started_at=now,
        status="queued",
        run_metadata={
            "request": request_spec,
            "provider_detail": provider_detail,
            "keyword_id": str(keyword.id) if keyword else None,
            "requested_by": str(auth.user.id),
        },
    )
    db.add(run)
    db.flush()
    db.add(
        Job(
            job_type="discover_run",
            payload={"run_id": str(run.id)},
            status="queued",
            priority=100,
            max_attempts=settings.job_max_attempts,
            scheduled_at=now,
        )
    )
    record_audit(
        db,
        action="discovery_run.create",
        actor_id=auth.user.id,
        actor_label=auth.user.email,
        entity_type="discovery_run",
        entity_id=str(run.id),
        after={
            "provider": provider_kind,
            "provider_detail": provider_detail,
            "query": query,
            "language": language,
            "country_code": country_code,
            "keyword_id": str(keyword.id) if keyword else None,
            "max_items": request_spec["max_items"],
        },
        ip_address=client_ip(request),
        request_id=request_id_of(request),
    )
    db.commit()
    db.refresh(run)
    return serialize_run(run)


@router.get("", summary="发现任务列表")
def list_discovery_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> DiscoveryRunListResponse:
    stmt = select(DiscoveryRun)
    count_stmt = select(func.count()).select_from(DiscoveryRun)
    if status:
        stmt = stmt.where(DiscoveryRun.status == status.strip())
        count_stmt = count_stmt.where(DiscoveryRun.status == status.strip())
    if provider:
        stmt = stmt.where(DiscoveryRun.provider == provider.strip())
        count_stmt = count_stmt.where(DiscoveryRun.provider == provider.strip())
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(DiscoveryRun.started_at.desc(), DiscoveryRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return DiscoveryRunListResponse(
        items=[serialize_run(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{run_id}", summary="发现任务详情")
def get_discovery_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_current_auth),
) -> DiscoveryRunOut:
    run = db.get(DiscoveryRun, run_id)
    if run is None:
        raise AppError(404, "DISCOVERY_RUN_NOT_FOUND", "发现任务不存在")
    return serialize_run(run)
