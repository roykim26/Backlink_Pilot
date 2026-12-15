from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.discovery.http import FetchError, Resolver
from app.discovery.providers.base import ProviderError
from app.discovery.providers.csv import CsvProvider
from app.discovery.providers.rss import RssProvider
from app.discovery.providers.search import SearchApiProvider
from app.discovery.providers.seed import SeedProvider
from app.discovery.urls import UrlError, normalize_url
from app.models import (
    DiscoveryRun,
    DiscoveryRunItem,
    Domain,
    ExternalApiUsage,
    Job,
    Opportunity,
)

VALID_OPPORTUNITY_TYPES = {
    "directory",
    "resource_page",
    "editorial",
    "community",
    "product_listing",
    "other",
}
MAX_EVIDENCE_ENTRIES = 10
MAX_INVALID_ITEMS_RECORDED = 50


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_url_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts: list[str] = []
    for line in raw.replace(",", "\n").splitlines():
        item = line.strip()
        if item and not item.startswith("#"):
            parts.append(item)
    # preserve order, drop exact duplicates
    seen: set[str] = set()
    result: list[str] = []
    for item in parts:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def resolve_provider_detail(provider_kind: str, settings: Settings) -> str:
    if provider_kind == "seed":
        return "seed_list"
    if provider_kind == "csv":
        return "csv_import"
    if provider_kind == "rss":
        return "rss_atom"
    if provider_kind == "search_api":
        return settings.search_provider if settings.search_provider in {"deepseek", "brave"} else "none"
    raise ProviderError("INVALID_PROVIDER", f"不支持的发现来源：{provider_kind}", retryable=False)


def check_search_allowed(
    db: Session,
    settings: Settings,
    provider_detail: str,
    *,
    exclude_run_id: uuid.UUID | None = None,
) -> None:
    """Enforce hard budget/volume gates before any paid Search API call."""
    if provider_detail == "deepseek":
        if not settings.deepseek_search_enabled:
            raise ProviderError("SEARCH_PROVIDER_DISABLED", "DeepSeek Search API 未启用", retryable=False)
        if not (settings.deepseek_search_api_key or settings.deepseek_api_key):
            raise ProviderError("SEARCH_PROVIDER_DISABLED", "缺少 DeepSeek Search API Key", retryable=False)
        provider_daily_limit = settings.deepseek_search_daily_limit
    elif provider_detail == "brave":
        if not settings.brave_search_enabled:
            raise ProviderError("SEARCH_PROVIDER_DISABLED", "Brave Search API 未启用", retryable=False)
        if not settings.brave_search_api_key:
            raise ProviderError("SEARCH_PROVIDER_DISABLED", "缺少 Brave Search API Key", retryable=False)
        provider_daily_limit = settings.brave_search_daily_limit
    else:
        raise ProviderError("SEARCH_PROVIDER_DISABLED", "SEARCH_PROVIDER 当前为 none，搜索 API 未启用", retryable=False)

    now = utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)

    run_stmt = select(func.count()).select_from(DiscoveryRun).where(
        DiscoveryRun.provider == "search_api",
        DiscoveryRun.started_at >= today_start,
    )
    if exclude_run_id is not None:
        run_stmt = run_stmt.where(DiscoveryRun.id != exclude_run_id)
    runs_today = int(db.scalar(run_stmt) or 0)
    if runs_today >= settings.discovery_max_queries_per_day:
        raise ProviderError(
            "DISCOVERY_QUERY_LIMIT_REACHED",
            f"今日搜索查询次数已达上限（{settings.discovery_max_queries_per_day} 次）",
            retryable=False,
        )

    attempts_today = int(
        db.scalar(
            select(func.count())
            .select_from(ExternalApiUsage)
            .where(
                ExternalApiUsage.provider == provider_detail,
                ExternalApiUsage.operation == "search",
                ExternalApiUsage.occurred_at >= today_start,
            )
        )
        or 0
    )
    if provider_daily_limit <= 0 or attempts_today >= provider_daily_limit:
        raise ProviderError(
            "SEARCH_DAILY_LIMIT_REACHED",
            f"{provider_detail} 今日调用次数已达上限（{provider_daily_limit} 次）",
            retryable=False,
        )

    spent_today = db.scalar(
        select(func.coalesce(func.sum(ExternalApiUsage.cost_usd), 0)).where(
            ExternalApiUsage.occurred_at >= today_start
        )
    )
    spent_month = db.scalar(
        select(func.coalesce(func.sum(ExternalApiUsage.cost_usd), 0)).where(
            ExternalApiUsage.occurred_at >= month_start
        )
    )
    if settings.external_api_daily_cost_limit_usd <= 0 or Decimal(str(spent_today or 0)) >= Decimal(
        str(settings.external_api_daily_cost_limit_usd)
    ):
        raise ProviderError(
            "EXTERNAL_API_BUDGET_EXCEEDED",
            "外部 API 当日费用预算已用尽或被设为 0（禁止付费调用）",
            retryable=False,
        )
    if settings.external_api_monthly_cost_limit_usd <= 0 or Decimal(str(spent_month or 0)) >= Decimal(
        str(settings.external_api_monthly_cost_limit_usd)
    ):
        raise ProviderError(
            "EXTERNAL_API_BUDGET_EXCEEDED",
            "外部 API 当月费用预算已用尽或被设为 0（禁止付费调用）",
            retryable=False,
        )


def _record_search_usage(
    db: Session,
    *,
    provider_detail: str,
    run_id: uuid.UUID,
    query: str,
    success: bool,
    unit_cost_usd: float,
    error_code: str | None = None,
) -> None:
    cost = Decimal(str(unit_cost_usd)) if success else Decimal("0")
    db.add(
        ExternalApiUsage(
            provider=provider_detail,
            operation="search",
            success=success,
            units=1,
            cost_usd=cost,
            usage_metadata={
                "run_id": str(run_id),
                "query": query[:500],
                "error_code": error_code,
            },
        )
    )


def _sanitize_request_for_metadata(request: dict) -> dict:
    sanitized = {k: v for k, v in request.items() if k != "csv_content"}
    if "csv_content" in request:
        sanitized["csv_chars"] = len(request.get("csv_content") or "")
    return sanitized


def _build_provider(
    request: dict,
    settings: Settings,
    client: httpx.AsyncClient,
    resolver: Resolver | None,
):
    provider_kind = request["provider"]
    if provider_kind == "seed":
        urls = request.get("seed_urls") or parse_url_list(settings.seed_urls)
        return SeedProvider(urls)
    if provider_kind == "csv":
        return CsvProvider(request.get("csv_content") or "", max_rows=settings.discovery_csv_max_rows)
    if provider_kind == "rss":
        urls = request.get("feed_urls") or parse_url_list(settings.rss_feed_urls)
        return RssProvider(
            urls,
            settings=settings,
            client=client,
            resolver=resolver,
            max_entries_per_feed=settings.rss_max_entries_per_feed,
        )
    if provider_kind == "search_api":
        return SearchApiProvider(settings=settings, client=client, resolver=resolver)
    raise ProviderError("INVALID_PROVIDER", f"不支持的发现来源：{provider_kind}", retryable=False)


def _candidate_opportunity_type(metadata: dict) -> str:
    value = (metadata or {}).get("opportunity_type")
    if isinstance(value, str) and value.strip().lower() in VALID_OPPORTUNITY_TYPES:
        return value.strip().lower()
    return "other"


def _candidate_language(candidate_meta: dict, run_language: str | None) -> str | None:
    value = (candidate_meta or {}).get("language")
    if isinstance(value, str) and value.strip():
        return value.strip()[:16]
    return run_language


def _candidate_category(candidate_meta: dict, fallback: str | None = None) -> str | None:
    value = (candidate_meta or {}).get("category")
    if isinstance(value, str) and value.strip():
        return value.strip()[:80]
    if isinstance(fallback, str) and fallback.strip():
        return fallback.strip()[:80]
    return None


def enqueue_evaluate_job(
    db: Session,
    settings: Settings,
    opportunity: Opportunity,
    *,
    priority: int = 100,
    now: datetime | None = None,
    force_fetch: bool = False,
) -> Job | None:
    """Enqueue one fetch/evaluate job per opportunity; skip when an active job exists."""
    existing = db.scalar(
        select(Job.id).where(
            Job.job_type == "fetch_evaluate_opportunity",
            Job.status.in_(("queued", "running")),
            Job.payload["opportunity_id"].astext == str(opportunity.id),
        )
    )
    if existing is not None:
        return None
    job = Job(
        job_type="fetch_evaluate_opportunity",
        payload={"opportunity_id": str(opportunity.id), "force_fetch": bool(force_fetch)},
        status="queued",
        priority=priority,
        max_attempts=settings.job_max_attempts,
        scheduled_at=now or utcnow(),
    )
    db.add(job)
    return job


def _merge_evidence(existing: dict, discovery_record: dict) -> dict:
    merged = dict(existing or {})
    discoveries = merged.get("discoveries")
    if not isinstance(discoveries, list):
        discoveries = []
    discoveries = list(discoveries)
    discoveries.append(discovery_record)
    if len(discoveries) > MAX_EVIDENCE_ENTRIES:
        discoveries = discoveries[-MAX_EVIDENCE_ENTRIES:]
    merged["discoveries"] = discoveries
    return merged


async def execute_discovery_run(
    db: Session,
    settings: Settings,
    run_id: uuid.UUID,
    *,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver | None = None,
) -> DiscoveryRun:
    """Execute a queued discovery run. Idempotent for already-successful runs.

    External provider errors are recorded on the run (status=failed) and returned,
    not raised; unexpected errors are propagated after marking the run failed.
    """
    run = db.scalar(select(DiscoveryRun).where(DiscoveryRun.id == run_id).with_for_update())
    if run is None:
        raise ProviderError("RUN_NOT_FOUND", "发现任务不存在", retryable=False)
    if run.status == "success":
        return run

    metadata = dict(run.run_metadata or {})
    request = metadata.get("request")
    if not isinstance(request, dict) or "provider" not in request:
        now = utcnow()
        run.status = "failed"
        run.finished_at = now
        run.error_message = "INVALID_RUN_REQUEST: 任务缺少发现参数"
        metadata["errors"] = [{"code": "INVALID_RUN_REQUEST", "message": run.error_message, "retryable": False}]
        run.run_metadata = metadata
        db.commit()
        return run

    provider_kind = request["provider"]
    query = request.get("query") or ""
    language = request.get("language") or "ja"
    country = request.get("country_code")
    provider_detail = resolve_provider_detail(provider_kind, settings)
    run.provider = provider_kind
    run.query = query or None
    run.language = language
    run.country_code = country
    run.status = "running"
    run.started_at = utcnow()
    run.finished_at = None
    run.error_message = None
    db.commit()

    owned_client = False
    active_client = client
    usage_logged = False
    search_unit_cost = 0.0
    try:
        if provider_kind == "search_api":
            check_search_allowed(db, settings, provider_detail, exclude_run_id=run.id)
            search_unit_cost = float(
                (settings.deepseek_search_cost_per_1000_usd if provider_detail == "deepseek" else settings.brave_search_cost_per_1000_usd)
            ) / 1000.0
        if active_client is None:
            active_client = httpx.AsyncClient()
            owned_client = True
        provider = _build_provider(request, settings, active_client, resolver)
        try:
            result = await provider.search(query, language, country)
        except ProviderError as exc:
            if provider_kind == "search_api":
                _record_search_usage(
                    db,
                    provider_detail=provider_detail,
                    run_id=run.id,
                    query=query,
                    success=False,
                    unit_cost_usd=search_unit_cost,
                    error_code=exc.code,
                )
                usage_logged = True
            run.status = "failed"
            run.finished_at = utcnow()
            run.error_message = f"{exc.code}: {exc.message}"
            metadata = dict(run.run_metadata or {})
            metadata["errors"] = [{"code": exc.code, "message": exc.message, "retryable": exc.retryable}]
            metadata["request"] = _sanitize_request_for_metadata(request)
            run.run_metadata = metadata
            db.commit()
            db.refresh(run)
            return run
        if provider_kind == "search_api" and not usage_logged:
            _record_search_usage(
                db,
                provider_detail=provider_detail,
                run_id=run.id,
                query=query,
                success=True,
                unit_cost_usd=search_unit_cost,
            )
            usage_logged = True

        result_meta = dict(result.metadata or {})
        if provider_kind == "rss":
            feeds = result_meta.get("feeds") or []
            if feeds and not any(bool(f.get("success")) for f in feeds):
                retryable = any(bool(f.get("retryable")) for f in feeds)
                errors = result_meta.get("errors") or []
                first = errors[0] if errors else {}
                raise ProviderError(
                    "RSS_FETCH_FAILED",
                    f"所有 RSS 源均获取失败：{first.get('error_code', 'UNKNOWN')}",
                    retryable=retryable,
                    details={"feeds": feeds},
                )

        items = list(result.items)
        found_count = len(items)
        max_items = int(request.get("max_items") or settings.discovery_max_items_per_run)
        max_items = max(1, min(max_items, settings.discovery_max_items_per_run))
        truncated_count = max(0, len(items) - max_items)
        items = items[:max_items]

        now_dt = utcnow()
        now_iso = now_dt.isoformat()
        new_count = 0
        duplicate_count = 0
        duplicate_in_run = 0
        invalid_items: list[dict] = []
        invalid_total = 0
        seen_urls: set[str] = set()

        for candidate in items:
            try:
                normalized = normalize_url(candidate.raw_url)
            except UrlError as exc:
                invalid_total += 1
                if len(invalid_items) < MAX_INVALID_ITEMS_RECORDED:
                    invalid_items.append(
                        {"raw_url": str(candidate.raw_url)[:500], "code": exc.code, "message": exc.message}
                    )
                continue
            key = normalized.normalized_url
            if key in seen_urls:
                duplicate_count += 1
                duplicate_in_run += 1
                continue
            seen_urls.add(key)

            host = normalized.host
            domain = db.scalar(select(Domain).where(Domain.domain == host).with_for_update())
            if domain is None:
                domain = Domain(
                    domain=host,
                    registrable_domain=normalized.registrable_domain,
                    country_code=country[:2].upper() if isinstance(country, str) and len(country) >= 2 else None,
                    primary_language=language[:16] if language else None,
                    domain_status="unknown",
                    first_seen_at=now_dt,
                    last_seen_at=now_dt,
                )
                db.add(domain)
                db.flush()
            else:
                domain.last_seen_at = now_dt
                if domain.registrable_domain is None:
                    domain.registrable_domain = normalized.registrable_domain

            candidate_meta = candidate.metadata or {}
            discovery_record = {
                "run_id": str(run.id),
                "provider": provider_kind,
                "provider_detail": provider_detail,
                "query": query or None,
                "keyword_id": metadata.get("keyword_id"),
                "discovered_at": now_iso,
                "position": candidate.position,
                "source_url": candidate.source_url,
            }
            opportunity = db.scalar(
                select(Opportunity).where(Opportunity.normalized_url == key).with_for_update()
            )
            is_new = opportunity is None
            if is_new:
                opportunity = Opportunity(
                    domain_id=domain.id,
                    source_url=(candidate.source_url or str(candidate.raw_url))[:2048],
                    normalized_url=key,
                    page_title=(candidate.title or None),
                    page_description=(candidate.description or None),
                    language=_candidate_language(candidate_meta, language),
                    category=_candidate_category(candidate_meta, request.get("category")),
                    opportunity_type=_candidate_opportunity_type(candidate_meta),
                    discovery_source=provider_kind,
                    discovery_query=query or None,
                    source_evidence={
                        "provider_detail": provider_detail,
                        "discoveries": [discovery_record],
                    },
                    page_status="new",
                    review_status="pending",
                    free_status="unknown",
                    exchange_status="unknown",
                    automation_policy="unknown",
                    discovered_at=now_dt,
                )
                db.add(opportunity)
                db.flush()
                new_count += 1
            else:
                duplicate_count += 1
                opportunity.source_evidence = _merge_evidence(opportunity.source_evidence, discovery_record)
                # Fill missing fields only; never overwrite existing curated content.
                if opportunity.page_title is None and candidate.title:
                    opportunity.page_title = candidate.title
                if opportunity.page_description is None and candidate.description:
                    opportunity.page_description = candidate.description
                if opportunity.language is None:
                    opportunity.language = _candidate_language(candidate_meta, language)
                if opportunity.category is None:
                    opportunity.category = _candidate_category(candidate_meta, request.get("category"))
                if opportunity.discovery_query is None and query:
                    opportunity.discovery_query = query

            if is_new or opportunity.page_status == "new":
                enqueue_evaluate_job(db, settings, opportunity, priority=100, now=now_dt)

            db.add(
                DiscoveryRunItem(
                    run_id=run.id,
                    opportunity_id=opportunity.id,
                    raw_url=str(candidate.raw_url)[:2048],
                    normalized_url=key,
                    position=candidate.position,
                    is_new=is_new,
                    raw_item={
                        "title": candidate.title,
                        "description": candidate.description,
                        "source_url": candidate.source_url,
                        "metadata": candidate_meta,
                    },
                )
            )

        run.found_count = found_count
        run.new_count = new_count
        run.duplicate_count = duplicate_count
        run.status = "success"
        run.finished_at = utcnow()
        run.error_message = None
        metadata = dict(run.run_metadata or {})
        metadata.update(
            {
                "provider_detail": provider_detail,
                "keyword_id": metadata.get("keyword_id"),
                "truncated_count": truncated_count,
                "invalid_count": invalid_total,
                "invalid_items": invalid_items,
                "duplicate_in_run": duplicate_in_run,
                "provider_metadata": result_meta,
                "request": _sanitize_request_for_metadata(request),
            }
        )
        if provider_kind == "rss":
            metadata["feeds"] = result_meta.get("feeds") or []
        run.run_metadata = metadata
        db.commit()
        db.refresh(run)
        return run
    except ProviderError as exc:
        db.rollback()
        run = db.get(DiscoveryRun, run_id)
        if run is None:
            raise
        if not usage_logged and provider_kind == "search_api":
            _record_search_usage(
                db,
                provider_detail=provider_detail,
                run_id=run_id,
                query=query,
                success=False,
                unit_cost_usd=search_unit_cost,
                error_code=exc.code,
            )
        run.status = "failed"
        run.finished_at = utcnow()
        run.error_message = f"{exc.code}: {exc.message}"
        metadata = dict(run.run_metadata or {})
        metadata["errors"] = [{"code": exc.code, "message": exc.message, "retryable": exc.retryable}]
        if isinstance(exc.details, dict) and "feeds" in exc.details:
            metadata["feeds"] = exc.details["feeds"]
        # keep request (including csv_content) for retry
        run.run_metadata = metadata
        db.commit()
        db.refresh(run)
        return run
    except Exception:
        db.rollback()
        run = db.get(DiscoveryRun, run_id)
        if run is not None and run.status != "success":
            run.status = "failed"
            run.finished_at = utcnow()
            run.error_message = "INTERNAL_ERROR: 发现任务执行异常"
            db.commit()
        raise
    finally:
        if owned_client and active_client is not None:
            await active_client.aclose()
