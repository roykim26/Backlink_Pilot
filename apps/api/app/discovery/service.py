from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import func, select, text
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
# Transaction-scoped advisory lock serializing budget check + reservation insert.
SEARCH_BUDGET_ADVISORY_LOCK_KEY = 0x424C5001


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
    unit_cost = _search_unit_cost(settings, provider_detail)
    _check_search_allowed_locked(db, settings, provider_detail, unit_cost=unit_cost, exclude_run_id=exclude_run_id)


def _search_unit_cost(settings: Settings, provider_detail: str) -> Decimal:
    if provider_detail == "deepseek":
        per_1000 = settings.deepseek_search_cost_per_1000_usd
    elif provider_detail == "brave":
        per_1000 = settings.brave_search_cost_per_1000_usd
    else:
        per_1000 = 0.0
    return Decimal(str(per_1000)) / Decimal("1000")


def _search_billing_policy(provider_detail: str) -> tuple[str, bool]:
    """Return (billing_rule, failure_billed).

    DeepSeek pricing is documented as per 1,000 successful requests, so failed
    requests are not billed. Brave pricing is listed per request; attempts that
    started an outbound request (including a local connection error before a
    response was received) are conservatively recorded as billed until the
    provider's invoice confirms otherwise. ``billed_request_count`` is thus a
    conservative accounting estimate, not a provider-confirmed charge; see
    ``billed_basis``. Requests blocked before any HTTP attempt (configuration,
    budget or preflight) are never counted as attempts or billed.
    """
    if provider_detail == "deepseek":
        return "success_only", False
    if provider_detail == "brave":
        return "per_request", True
    return "unknown", False


def _billing_summary(
    provider_detail: str,
    *,
    success: bool,
    external_requests: int,
    unit_cost_usd: Decimal,
) -> dict[str, Any]:
    rule, failure_billed = _search_billing_policy(provider_detail)
    ext = max(0, int(external_requests or 0))
    attempts = 1 if (success or ext > 0) else 0
    billed = 1 if (success or (failure_billed and ext > 0)) else 0
    cost = Decimal(str(unit_cost_usd)) if billed else Decimal("0")
    billed_basis = "none" if not billed else ("actual" if success else "conservative_attempt")
    cost_basis = "actual" if success else ("conservative" if billed else "none")
    return {
        "attempts": attempts,
        "external_request_count": ext,
        "successful_request_count": 1 if success else 0,
        "billed_request_count": billed,
        "billed_basis": billed_basis,
        "cost_basis": cost_basis,
        "billing_rule": rule,
        "failure_billed": failure_billed,
        "unit_cost_usd": str(unit_cost_usd),
        "cost_usd": str(cost),
        "budget_status": "settled",
        "reconcile_required": False,
        "reserved": False,
    }


def _search_usage_counts_as_attempt(
    metadata: dict[str, Any] | None,
    *,
    success: bool = False,
) -> bool:
    """Whether one usage row consumes the provider's daily attempt allowance.

    A reservation that was released without any external request (attempts=0,
    external_request_count=0, not billed, not successful) must not occupy the
    daily attempt quota. Still-reserved rows (crashed/in-flight), rows with an
    actual attempt, successful rows, and legacy rows without accounting
    metadata are counted conservatively.
    """
    if success:
        return True
    if not metadata:
        return True
    if metadata.get("reserved") is True or metadata.get("status") == "reserved":
        return True
    if not any(
        key in metadata
        for key in (
            "attempts",
            "external_request_count",
            "successful_request_count",
            "billed_request_count",
        )
    ):
        return True
    for key in ("attempts", "external_request_count", "successful_request_count", "billed_request_count"):
        try:
            if int(metadata.get(key) or 0) > 0:
                return True
        except (TypeError, ValueError):
            return True
    return False


def _check_search_allowed_locked(
    db: Session,
    settings: Settings,
    provider_detail: str,
    *,
    unit_cost: Decimal,
    exclude_run_id: uuid.UUID | None = None,
) -> None:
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

    usage_rows_today = db.execute(
        select(ExternalApiUsage.success, ExternalApiUsage.usage_metadata).where(
            ExternalApiUsage.provider == provider_detail,
            ExternalApiUsage.operation == "search",
            ExternalApiUsage.occurred_at >= today_start,
        )
    ).all()
    attempts_today = sum(
        1
        for row in usage_rows_today
        if _search_usage_counts_as_attempt(row.usage_metadata, success=bool(row.success))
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
    daily_limit = Decimal(str(settings.external_api_daily_cost_limit_usd))
    monthly_limit = Decimal(str(settings.external_api_monthly_cost_limit_usd))
    if daily_limit <= 0 or Decimal(str(spent_today or 0)) + unit_cost > daily_limit:
        raise ProviderError(
            "EXTERNAL_API_BUDGET_EXCEEDED",
            "外部 API 当日费用预算已用尽或被设为 0（禁止付费调用）",
            retryable=False,
        )
    if monthly_limit <= 0 or Decimal(str(spent_month or 0)) + unit_cost > monthly_limit:
        raise ProviderError(
            "EXTERNAL_API_BUDGET_EXCEEDED",
            "外部 API 当月费用预算已用尽或被设为 0（禁止付费调用）",
            retryable=False,
        )


def reserve_search_call(
    db: Session,
    settings: Settings,
    provider_detail: str,
    *,
    run_id: uuid.UUID,
    query: str,
    unit_cost_usd: Decimal | None = None,
) -> uuid.UUID:
    """Atomically reserve one paid search call before any external HTTP request.

    A PostgreSQL transaction-scoped advisory lock serializes the budget/limit
    check and the reservation row insert, so concurrent runs cannot both spend
    the last remaining budget. The reservation is committed before the HTTP
    request and carries the full unit cost until finalized.
    """
    unit_cost = (
        Decimal(str(unit_cost_usd))
        if unit_cost_usd is not None
        else _search_unit_cost(settings, provider_detail)
    )
    rule, failure_billed = _search_billing_policy(provider_detail)
    try:
        db.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": SEARCH_BUDGET_ADVISORY_LOCK_KEY},
        )
        _check_search_allowed_locked(
            db,
            settings,
            provider_detail,
            unit_cost=unit_cost,
            exclude_run_id=run_id,
        )
        usage = ExternalApiUsage(
            provider=provider_detail,
            operation="search",
            success=False,
            units=1,
            cost_usd=unit_cost,
            occurred_at=utcnow(),
            usage_metadata={
                "run_id": str(run_id),
                "query": query[:500],
                "reserved": True,
                "status": "reserved",
                "attempts": 0,
                "external_request_count": 0,
                "successful_request_count": 0,
                "billed_request_count": 0,
                "billed_basis": "none",
                "billing_rule": rule,
                "failure_billed": failure_billed,
                "unit_cost_usd": str(unit_cost),
            },
        )
        db.add(usage)
        db.commit()
        return usage.id
    except Exception:
        db.rollback()
        raise


def finalize_search_usage(
    db: Session,
    usage_id: uuid.UUID,
    *,
    success: bool,
    external_requests: int,
    error_code: str | None = None,
) -> None:
    """Finalize a reservation with actual attempt/success/billing accounting."""
    usage = db.get(ExternalApiUsage, usage_id)
    if usage is None:
        return
    metadata = dict(usage.usage_metadata or {})
    failure_billed = bool(metadata.get("failure_billed"))
    rule = str(metadata.get("billing_rule") or "unknown")
    unit_cost = Decimal(str(metadata.get("unit_cost_usd") or "0"))
    ext = max(0, int(external_requests or 0))
    attempts = 1 if (success or ext > 0) else 0
    billed = bool(success) or (failure_billed and ext > 0)
    cost = unit_cost if billed else Decimal("0")
    billed_basis = "none" if not billed else ("actual" if success else "conservative_attempt")
    cost_basis = "actual" if success else ("conservative" if billed else "none")
    usage.success = bool(success)
    usage.units = 1
    usage.cost_usd = cost
    metadata.update(
        {
            "reserved": False,
            "status": "completed" if success else "failed",
            "attempts": attempts,
            "external_request_count": ext,
            "successful_request_count": 1 if success else 0,
            "billed_request_count": 1 if billed else 0,
            "billed_basis": billed_basis,
            "cost_basis": cost_basis,
            "billing_rule": rule,
            "failure_billed": failure_billed,
            "final_cost_usd": str(cost),
            "budget_status": "settled",
            "reconcile_required": False,
        }
    )
    if error_code:
        metadata["error_code"] = error_code
    usage.usage_metadata = metadata
    db.commit()


def recover_stale_search_reservations(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Reclaim search-budget reservations abandoned by a crashed process.

    A reservation is committed before the provider HTTP request and finalized
    afterwards. If the process dies in between, the row would keep
    ``reserved=True`` forever and occupy the daily/monthly budget. Rows older
    than ``search_reservation_timeout_minutes`` are marked ``unknown`` with
    provider-specific conservative cost accounting:

    - per-request providers (Brave): assume the request may have left the
      process -> keep the reserved unit cost (billed_request_count=1,
      billed_basis=conservative_attempt, cost_basis=conservative);
    - success-only providers (DeepSeek): billing cannot be confirmed without
      the provider response -> keep the reserved unit cost as an unknown
      occupation (billed_request_count=0, billed_basis=unknown,
      cost_basis=unknown) so available budget is never inflated until a manual
      reconciliation (``reconcile_search_usage``) confirms 0 or the actual cost.

    Both cases carry ``budget_status=unknown_reserved`` and
    ``reconcile_required=true`` until reconciled.

    Only rows still in the reserved state are touched; finalized rows and
    fresh reservations are never modified. ``FOR UPDATE SKIP LOCKED`` makes
    concurrent scheduler ticks idempotent without blocking each other.
    """
    current = now or utcnow()
    cutoff = current - timedelta(minutes=settings.search_reservation_timeout_minutes)
    rows = db.scalars(
        select(ExternalApiUsage)
        .where(
            ExternalApiUsage.operation == "search",
            ExternalApiUsage.occurred_at <= cutoff,
            ExternalApiUsage.usage_metadata["reserved"].astext == "true",
        )
        .with_for_update(skip_locked=True)
    ).all()
    recovered_ids: list[str] = []
    try:
        for usage in rows:
            metadata = dict(usage.usage_metadata or {})
            if metadata.get("reserved") is not True or metadata.get("status") != "reserved":
                continue
            rule, failure_billed = _search_billing_policy(usage.provider)
            unit_cost = Decimal(str(metadata.get("unit_cost_usd") or usage.cost_usd or "0"))
            # We cannot know whether the request left the process or whether
            # the provider billed it. Keep the full unit cost occupied in both
            # rules until manual reconciliation confirms 0 or the actual cost.
            external_requests = 1
            billed = bool(failure_billed and external_requests > 0)
            cost = unit_cost
            billed_basis = "conservative_attempt" if billed else "unknown"
            cost_basis = "conservative" if billed else "unknown"
            usage.success = False
            usage.units = 1
            usage.cost_usd = cost
            metadata.update(
                {
                    "reserved": False,
                    "status": "unknown",
                    "attempts": 1,
                    "external_request_count": external_requests,
                    "successful_request_count": 0,
                    "billed_request_count": 1 if billed else 0,
                    "billed_basis": billed_basis,
                    "cost_basis": cost_basis,
                    "billing_rule": rule,
                    "failure_billed": failure_billed,
                    "final_cost_usd": str(cost),
                    "budget_status": "unknown_reserved",
                    "reconcile_required": True,
                    "recovered_at": current.isoformat(),
                    "recovery_reason": "reservation_lease_expired",
                }
            )
            usage.usage_metadata = metadata
            recovered_ids.append(str(usage.id))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "recovered_count": len(recovered_ids),
        "usage_ids": recovered_ids,
    }


def reconcile_search_usage(
    db: Session,
    usage_id: uuid.UUID,
    *,
    confirmed_cost_usd: Decimal | str,
    confirmed_requests: int,
    by: str,
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Settle one ``unknown_reserved`` search usage with provider-confirmed values.

    Only rows left in the unknown/reconcile-required state by
    ``recover_stale_search_reservations`` may be reconciled. The confirmed
    cost releases the held unit cost (0) or records the actual charge;
    ``billed_basis`` becomes ``confirmed_actual`` / ``confirmed_zero`` and
    ``budget_status`` becomes ``settled``. Re-reconciling an already settled
    row is rejected so an operator cannot overwrite a confirmed value by
    accident.
    """
    try:
        cost = Decimal(str(confirmed_cost_usd))
    except Exception as exc:  # noqa: BLE001 - normalize all parse errors
        raise ValueError(f"确认费用不是合法数字：{confirmed_cost_usd!r}") from exc
    if not cost.is_finite() or cost < 0:
        raise ValueError("确认费用必须是非负有限数字")
    try:
        requests = int(confirmed_requests)
    except (TypeError, ValueError) as exc:
        raise ValueError("确认请求次数必须是非负整数") from exc
    if requests < 0:
        raise ValueError("确认请求次数必须是非负整数")
    if cost > 0 and requests < 1:
        raise ValueError("确认费用大于 0 时确认请求次数必须至少为 1")
    actor = (by or "").strip()
    if not actor:
        raise ValueError("对账操作人 by 不能为空")

    current = now or utcnow()
    try:
        usage = db.scalar(
            select(ExternalApiUsage)
            .where(ExternalApiUsage.id == usage_id)
            .with_for_update()
        )
        if usage is None:
            raise ValueError("用量记录不存在")
        if usage.operation != "search":
            raise ValueError("只能对账搜索调用用量记录")
        metadata = dict(usage.usage_metadata or {})
        if metadata.get("status") != "unknown" or metadata.get("reconcile_required") is not True:
            raise ValueError("该用量记录不是待对账的未知占用（可能已对账或已终结）")

        settled = cost > 0
        previous = {
            "cost_usd": str(usage.cost_usd),
            "status": "unknown",
            "billed_basis": metadata.get("billed_basis"),
            "cost_basis": metadata.get("cost_basis"),
            "budget_status": metadata.get("budget_status"),
            "external_request_count": metadata.get("external_request_count"),
            "billed_request_count": metadata.get("billed_request_count"),
        }
        usage.success = settled
        usage.units = 1
        usage.cost_usd = cost
        metadata.update(
            {
                "status": "completed" if settled else "failed",
                "external_request_count": requests,
                "successful_request_count": 1 if settled else 0,
                "billed_request_count": 1 if settled else 0,
                "billed_basis": "confirmed_actual" if settled else "confirmed_zero",
                "cost_basis": "actual" if settled else "none",
                "budget_status": "settled",
                "reconcile_required": False,
                "final_cost_usd": str(cost),
                "cost_usd": str(cost),
                "reconciled_by": actor,
                "reconciled_at": current.isoformat(),
                "reconcile_note": note,
                "pre_reconcile": previous,
            }
        )
        usage.usage_metadata = metadata
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "usage_id": str(usage.id),
        "provider": usage.provider,
        "cost_usd": str(cost),
        "confirmed_requests": requests,
        "status": metadata["status"],
        "billed_basis": metadata["billed_basis"],
        "budget_status": metadata["budget_status"],
        "reconciled_by": actor,
        "reconciled_at": metadata["reconciled_at"],
    }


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
    reservation_id: uuid.UUID | None = None
    usage_finalized = False
    search_request_succeeded = False
    provider = None
    search_unit_cost = Decimal("0")
    search_external_requests = 0
    try:
        if provider_kind == "search_api":
            search_unit_cost = _search_unit_cost(settings, provider_detail)
            reservation_id = reserve_search_call(
                db,
                settings,
                provider_detail,
                run_id=run_id,
                query=query,
                unit_cost_usd=search_unit_cost,
            )
        if active_client is None:
            # Pinned-IP public fetches must use the original hostname for TLS
            # SNI/certificate verification. Ambient system/env proxies route
            # through httpcore's proxy path, which drops the sni_hostname
            # extension and would validate the pinned IP instead.
            active_client = httpx.AsyncClient(trust_env=provider_kind == "search_api")
            owned_client = True
        provider = _build_provider(request, settings, active_client, resolver)
        try:
            result = await provider.search(query, language, country)
        except ProviderError as exc:
            if provider_kind == "search_api":
                search_external_requests = int(getattr(provider, "external_request_count", 0) or 0)
                if reservation_id is not None and not usage_finalized:
                    finalize_search_usage(
                        db,
                        reservation_id,
                        success=False,
                        external_requests=search_external_requests,
                        error_code=exc.code,
                    )
                    usage_finalized = True
            run.status = "failed"
            run.finished_at = utcnow()
            run.error_message = f"{exc.code}: {exc.message}"
            metadata = dict(run.run_metadata or {})
            metadata["errors"] = [{"code": exc.code, "message": exc.message, "retryable": exc.retryable}]
            metadata["request"] = _sanitize_request_for_metadata(request)
            if provider_kind == "search_api":
                metadata["external_request_count"] = search_external_requests
                metadata["billing"] = _billing_summary(
                    provider_detail,
                    success=False,
                    external_requests=search_external_requests,
                    unit_cost_usd=search_unit_cost,
                )
            run.run_metadata = metadata
            db.commit()
            db.refresh(run)
            return run
        if provider_kind == "search_api":
            search_request_succeeded = True
            search_external_requests = int(getattr(provider, "external_request_count", 0) or 0)
            if reservation_id is not None and not usage_finalized:
                finalize_search_usage(
                    db,
                    reservation_id,
                    success=True,
                    external_requests=search_external_requests,
                )
                usage_finalized = True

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
        if provider_kind == "search_api":
            metadata["external_request_count"] = search_external_requests
            metadata["billing"] = _billing_summary(
                provider_detail,
                success=True,
                external_requests=search_external_requests,
                unit_cost_usd=search_unit_cost,
            )
        if provider_kind == "rss":
            feeds = result_meta.get("feeds") or []
            metadata["feeds"] = feeds
            metadata["external_request_count"] = len(feeds)
        run.run_metadata = metadata
        db.commit()
        db.refresh(run)
        return run
    except ProviderError as exc:
        db.rollback()
        run = db.get(DiscoveryRun, run_id)
        if run is None:
            raise
        if provider_kind == "search_api":
            search_external_requests = int(getattr(provider, "external_request_count", 0) or 0)
            if reservation_id is not None and not usage_finalized:
                finalize_search_usage(
                    db,
                    reservation_id,
                    success=search_request_succeeded,
                    external_requests=search_external_requests,
                    error_code=None if search_request_succeeded else exc.code,
                )
                usage_finalized = True
        run.status = "failed"
        run.finished_at = utcnow()
        run.error_message = f"{exc.code}: {exc.message}"
        metadata = dict(run.run_metadata or {})
        metadata["errors"] = [{"code": exc.code, "message": exc.message, "retryable": exc.retryable}]
        if isinstance(exc.details, dict) and "feeds" in exc.details:
            metadata["feeds"] = exc.details["feeds"]
        if provider_kind == "search_api":
            metadata["external_request_count"] = search_external_requests
            metadata["billing"] = _billing_summary(
                provider_detail,
                success=search_request_succeeded,
                external_requests=search_external_requests,
                unit_cost_usd=search_unit_cost,
            )
        # keep request (including csv_content) for retry
        run.run_metadata = metadata
        db.commit()
        db.refresh(run)
        return run
    except Exception:
        db.rollback()
        if provider_kind == "search_api" and reservation_id is not None and not usage_finalized:
            search_external_requests = int(getattr(provider, "external_request_count", 0) or 0)
            try:
                finalize_search_usage(
                    db,
                    reservation_id,
                    success=search_request_succeeded,
                    external_requests=search_external_requests,
                    error_code=None if search_request_succeeded else "INTERNAL_ERROR",
                )
                usage_finalized = True
            except Exception:
                db.rollback()
        run = db.get(DiscoveryRun, run_id)
        if run is not None and run.status != "success":
            run.status = "failed"
            run.finished_at = utcnow()
            run.error_message = "INTERNAL_ERROR: 发现任务执行异常"
            if provider_kind == "search_api":
                metadata = dict(run.run_metadata or {})
                metadata["external_request_count"] = search_external_requests
                metadata["billing"] = _billing_summary(
                    provider_detail,
                    success=search_request_succeeded,
                    external_requests=search_external_requests,
                    unit_cost_usd=search_unit_cost,
                )
                run.run_metadata = metadata
            db.commit()
        raise
    finally:
        if owned_client and active_client is not None:
            await active_client.aclose()
