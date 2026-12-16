from __future__ import annotations

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier

import httpx
import pytest
from sqlalchemy import select

import app.discovery.service as discovery_service
from app.config import Settings
from app.db import get_session_factory
from app.discovery.providers.base import ProviderError
from app.discovery.service import (
    execute_discovery_run,
    finalize_search_usage,
    recover_stale_search_reservations,
    reserve_search_call,
    utcnow,
)
from app.models import DiscoveryRun, ExternalApiUsage
from app.routers.discovery_runs import serialize_run
from app.workflows.scheduler import execute_workflow


def _settings(**overrides) -> Settings:
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": os.environ["DATABASE_URL"],
        "app_env": "test",
        "cookie_secure": False,
        "search_provider": "brave",
        "brave_search_enabled": True,
        "brave_search_api_key": "brave-test-key",
        "brave_search_daily_limit": 10,
        "external_api_daily_cost_limit_usd": 1.0,
        "external_api_monthly_cost_limit_usd": 5.0,
        "discovery_max_queries_per_day": 20,
        "deepseek_search_enabled": False,
        "deepseek_search_api_key": "",
        "deepseek_search_daily_limit": 0,
    }
    base.update(overrides)
    return Settings(**base)


def _deepseek_settings(**overrides) -> Settings:
    base = {
        "search_provider": "deepseek",
        "deepseek_search_enabled": True,
        "deepseek_search_api_key": "ds-test-key",
        "deepseek_search_daily_limit": 10,
        "brave_search_enabled": False,
    }
    base.update(overrides)
    return _settings(**base)


def _make_run(db, **request_overrides) -> DiscoveryRun:
    request = {
        "provider": "search_api",
        "query": "無料 掲載",
        "language": "ja",
        "country_code": "JP",
        "max_items": 20,
    }
    request.update(request_overrides)
    run = DiscoveryRun(
        provider="search_api",
        query=request["query"],
        language=request["language"],
        country_code=request["country_code"],
        started_at=utcnow(),
        status="queued",
        run_metadata={"request": request, "provider_detail": "brave"},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def test_reserve_search_call_is_atomic_budget_reservation(db):
    # 预算 0.007，单次 Brave 成本 0.005：第一次通过后已承诺成本 0.005，
    # 第二次若只看已发生费用 0.005 < 0.007 会被错误放行；预留后必须拒绝。
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=0.007,
        external_api_monthly_cost_limit_usd=5.0,
    )
    usage_id = reserve_search_call(
        db, settings, "brave", run_id=uuid.uuid4(), query="first"
    )
    usage = db.get(ExternalApiUsage, usage_id)
    assert usage is not None
    assert usage.cost_usd == Decimal("0.005")
    assert usage.usage_metadata["reserved"] is True
    assert usage.usage_metadata["attempts"] == 0
    assert usage.usage_metadata["external_request_count"] == 0
    assert usage.usage_metadata["billed_basis"] == "none"

    with pytest.raises(ProviderError) as exc:
        reserve_search_call(db, settings, "brave", run_id=uuid.uuid4(), query="second")
    assert exc.value.code == "EXTERNAL_API_BUDGET_EXCEEDED"

    # 请求实际发出前取消（external_requests=0）：不产生费用，预算释放后可再次预留
    finalize_search_usage(db, usage_id, success=False, external_requests=0)
    db.refresh(usage)
    assert usage.cost_usd == Decimal("0")
    assert usage.usage_metadata["billed_request_count"] == 0
    usage_id2 = reserve_search_call(
        db, settings, "brave", run_id=uuid.uuid4(), query="third"
    )
    assert db.get(ExternalApiUsage, usage_id2).cost_usd == Decimal("0.005")


def test_reserve_search_call_serializes_concurrent_spending(db):
    settings = _settings(
        brave_search_daily_limit=50,
        external_api_daily_cost_limit_usd=0.005,
        external_api_monthly_cost_limit_usd=5.0,
    )
    barrier = Barrier(2)
    session_factory = get_session_factory()

    def worker(index: int) -> str:
        session = session_factory()
        try:
            barrier.wait(timeout=5)
            usage_id = reserve_search_call(
                session, settings, "brave", run_id=uuid.uuid4(), query=f"concurrent-{index}"
            )
            return f"ok:{usage_id}"
        except ProviderError as exc:
            return f"error:{exc.code}"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, range(2)))
    assert sum(r.startswith("ok:") for r in results) == 1
    assert results.count("error:EXTERNAL_API_BUDGET_EXCEEDED") == 2 - sum(
        r.startswith("ok:") for r in results
    )
    db.expire_all()
    rows = db.scalars(select(ExternalApiUsage)).all()
    assert len(rows) == 1 and rows[0].cost_usd == Decimal("0.005")


def test_search_failure_billing_follows_provider_rule(db):
    brave_settings = _settings(brave_search_daily_limit=10, external_api_daily_cost_limit_usd=1.0)
    brave_id = reserve_search_call(db, brave_settings, "brave", run_id=uuid.uuid4(), query="brave fail")
    finalize_search_usage(db, brave_id, success=False, external_requests=1, error_code="SEARCH_RATE_LIMITED")
    brave_usage = db.get(ExternalApiUsage, brave_id)
    db.refresh(brave_usage)
    assert brave_usage.success is False
    assert brave_usage.cost_usd == Decimal("0.005")
    assert brave_usage.usage_metadata["billed_request_count"] == 1
    assert brave_usage.usage_metadata["failure_billed"] is True
    assert brave_usage.usage_metadata["billing_rule"] == "per_request"

    # Brave 未实际发出 HTTP 请求（例如本地校验失败）：不计费
    brave_no_request = reserve_search_call(db, brave_settings, "brave", run_id=uuid.uuid4(), query="no request")
    finalize_search_usage(db, brave_no_request, success=False, external_requests=0)
    usage = db.get(ExternalApiUsage, brave_no_request)
    db.refresh(usage)
    assert usage.cost_usd == Decimal("0")
    assert usage.usage_metadata["billed_request_count"] == 0

    deepseek_settings = _deepseek_settings(
        external_api_daily_cost_limit_usd=1.0,
        deepseek_search_daily_limit=10,
    )
    deepseek_id = reserve_search_call(db, deepseek_settings, "deepseek", run_id=uuid.uuid4(), query="ds fail")
    finalize_search_usage(db, deepseek_id, success=False, external_requests=1, error_code="SEARCH_RATE_LIMITED")
    deepseek_usage = db.get(ExternalApiUsage, deepseek_id)
    db.refresh(deepseek_usage)
    assert deepseek_usage.success is False
    assert deepseek_usage.cost_usd == Decimal("0")
    assert deepseek_usage.usage_metadata["billed_request_count"] == 0
    assert deepseek_usage.usage_metadata["failure_billed"] is False
    assert deepseek_usage.usage_metadata["billing_rule"] == "success_only"

    deepseek_ok = reserve_search_call(db, deepseek_settings, "deepseek", run_id=uuid.uuid4(), query="ds ok")
    finalize_search_usage(db, deepseek_ok, success=True, external_requests=1)
    usage_ok = db.get(ExternalApiUsage, deepseek_ok)
    db.refresh(usage_ok)
    assert usage_ok.success is True
    assert usage_ok.cost_usd == Decimal("0.00075")
    assert usage_ok.usage_metadata["billed_request_count"] == 1


def test_execute_search_run_records_external_request_and_billing(db):
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=5.0,
    )
    run = _make_run(db)
    handler = lambda request: httpx.Response(
        200,
        json={"web": {"results": [{"title": "T", "url": "https://example.org/a", "description": "D"}]}},
    )

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await execute_discovery_run(db, settings, run.id, client=client)

    out = asyncio.run(go())
    assert out.status == "success"
    metadata = out.run_metadata
    assert metadata["external_request_count"] == 1
    billing = metadata["billing"]
    assert billing["attempts"] == 1
    assert billing["successful_request_count"] == 1
    assert billing["external_request_count"] == 1
    assert billing["billed_request_count"] == 1
    assert billing["billing_rule"] == "per_request"
    out_model = serialize_run(out)
    assert out_model.external_request_count == 1
    assert out_model.attempt_count == 1
    assert out_model.successful_request_count == 1
    assert out_model.billed_request_count == 1
    assert out_model.billing_rule == "per_request"
    usage = db.scalar(select(ExternalApiUsage).where(ExternalApiUsage.provider == "brave"))
    assert usage is not None and usage.success is True and usage.cost_usd == Decimal("0.005")
    assert usage.usage_metadata["attempts"] == 1
    assert usage.usage_metadata["billed_basis"] == "actual"


def test_billing_summary_zero_attempts_when_blocked_before_external_request(db):
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=0.001,
        external_api_monthly_cost_limit_usd=1.0,
    )
    run = _make_run(db)

    async def go():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))
        ) as client:
            return await execute_discovery_run(db, settings, run.id, client=client)

    out = asyncio.run(go())
    assert out.status == "failed"
    assert out.error_message and out.error_message.startswith("EXTERNAL_API_BUDGET_EXCEEDED")
    billing = out.run_metadata["billing"]
    assert billing["attempts"] == 0
    assert billing["external_request_count"] == 0
    assert billing["successful_request_count"] == 0
    assert billing["billed_request_count"] == 0
    assert billing["billed_basis"] == "none"
    assert billing["cost_usd"] == "0"
    assert serialize_run(out).attempt_count == 0
    assert db.scalar(select(ExternalApiUsage)) is None


def test_brave_local_connection_failure_is_conservative_billed_attempt(db):
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=5.0,
    )
    run = _make_run(db)

    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await execute_discovery_run(db, settings, run.id, client=client)

    out = asyncio.run(go())
    assert out.status == "failed"
    assert out.error_message and out.error_message.startswith("SEARCH_REQUEST_FAILED")
    billing = out.run_metadata["billing"]
    assert billing["attempts"] == 1
    assert billing["external_request_count"] == 1
    assert billing["successful_request_count"] == 0
    assert billing["billed_request_count"] == 1
    assert billing["billed_basis"] == "conservative_attempt"
    assert billing["cost_usd"] == "0.005"
    assert serialize_run(out).attempt_count == 1
    usage = db.scalar(select(ExternalApiUsage).where(ExternalApiUsage.provider == "brave"))
    assert usage is not None and usage.success is False and usage.cost_usd == Decimal("0.005")
    assert usage.usage_metadata["attempts"] == 1
    assert usage.usage_metadata["billed_request_count"] == 1
    assert usage.usage_metadata["billed_basis"] == "conservative_attempt"


@pytest.mark.parametrize("provider", ["brave", "deepseek"])
def test_execute_failed_search_run_records_billing_rule_and_request_count(db, provider):
    settings = (
        _settings(
            brave_search_daily_limit=10,
            external_api_daily_cost_limit_usd=1.0,
            external_api_monthly_cost_limit_usd=5.0,
        )
        if provider == "brave"
        else _deepseek_settings(
            deepseek_search_daily_limit=10,
            external_api_daily_cost_limit_usd=1.0,
            external_api_monthly_cost_limit_usd=5.0,
        )
    )
    run = _make_run(db, **({"provider_detail": provider}))
    run.run_metadata = {**run.run_metadata, "provider_detail": provider}
    db.commit()

    async def go():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(429, json={"error": "rate"}))
        ) as client:
            return await execute_discovery_run(db, settings, run.id, client=client)

    out = asyncio.run(go())
    assert out.status == "failed"
    metadata = out.run_metadata
    assert metadata["external_request_count"] == 1
    billing = metadata["billing"]
    assert billing["external_request_count"] == 1
    assert billing["successful_request_count"] == 0
    assert billing["failure_billed"] is (provider == "brave")
    assert billing["billing_rule"] == ("per_request" if provider == "brave" else "success_only")
    assert billing["billed_request_count"] == (1 if provider == "brave" else 0)
    out_model = serialize_run(out)
    assert out_model.external_request_count == 1
    assert out_model.successful_request_count == 0
    assert out_model.billed_request_count == (1 if provider == "brave" else 0)
    usage = db.scalar(select(ExternalApiUsage).where(ExternalApiUsage.provider == provider))
    assert usage is not None and usage.success is False
    assert usage.cost_usd == (Decimal("0.005") if provider == "brave" else Decimal("0"))


@pytest.mark.parametrize("provider", ["brave", "deepseek"])
def test_search_success_then_post_processing_failure_preserves_success_billing(
    db, monkeypatch, provider
):
    settings = (
        _settings(
            brave_search_daily_limit=10,
            external_api_daily_cost_limit_usd=1.0,
            external_api_monthly_cost_limit_usd=5.0,
        )
        if provider == "brave"
        else _deepseek_settings(
            deepseek_search_daily_limit=10,
            external_api_daily_cost_limit_usd=1.0,
            external_api_monthly_cost_limit_usd=5.0,
        )
    )
    run = _make_run(db, provider_detail=provider)
    run.run_metadata = {**run.run_metadata, "provider_detail": provider}
    db.commit()

    handler = lambda request: httpx.Response(
        200,
        json={"results": [{"title": "T", "url": "https://example.org/a", "description": "D"}]},
    )

    def boom(*args, **kwargs):
        raise RuntimeError("simulated post-search failure")

    monkeypatch.setattr(discovery_service, "enqueue_evaluate_job", boom)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(RuntimeError, match="simulated post-search failure"):
                await execute_discovery_run(db, settings, run.id, client=client)

    asyncio.run(go())
    db.expire_all()
    stored_run = db.get(DiscoveryRun, run.id)
    assert stored_run is not None and stored_run.status == "failed"
    metadata = stored_run.run_metadata
    assert metadata["external_request_count"] == 1
    billing = metadata["billing"]
    expected_cost = Decimal("0.00075") if provider == "deepseek" else Decimal("0.005")
    assert billing["successful_request_count"] == 1
    assert billing["billed_request_count"] == 1
    assert billing["billing_rule"] == ("success_only" if provider == "deepseek" else "per_request")
    assert Decimal(billing["cost_usd"]) == expected_cost
    out_model = serialize_run(stored_run)
    assert out_model.successful_request_count == 1
    assert out_model.billed_request_count == 1
    usage = db.scalar(select(ExternalApiUsage).where(ExternalApiUsage.provider == provider))
    assert usage is not None and usage.success is True
    assert usage.cost_usd == expected_cost
    assert usage.usage_metadata["billed_request_count"] == 1


def test_recover_stale_search_reservations_marks_unknown_with_provider_rules(db):
    brave_settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=5.0,
    )
    deepseek_settings = _deepseek_settings(
        deepseek_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=5.0,
    )
    brave_id = reserve_search_call(db, brave_settings, "brave", run_id=uuid.uuid4(), query="crashed brave")
    deepseek_id = reserve_search_call(
        db, deepseek_settings, "deepseek", run_id=uuid.uuid4(), query="crashed deepseek"
    )
    finalized_id = reserve_search_call(
        db, deepseek_settings, "deepseek", run_id=uuid.uuid4(), query="already finalized"
    )
    finalize_search_usage(db, finalized_id, success=False, external_requests=1, error_code="SEARCH_RATE_LIMITED")
    fresh_id = reserve_search_call(db, brave_settings, "brave", run_id=uuid.uuid4(), query="still running")

    now = utcnow()
    stale_at = now - timedelta(minutes=brave_settings.search_reservation_timeout_minutes + 1)
    for usage_id in (brave_id, deepseek_id, finalized_id):
        usage = db.get(ExternalApiUsage, usage_id)
        assert usage is not None
        usage.occurred_at = stale_at
    db.commit()

    outcome = recover_stale_search_reservations(db, brave_settings, now=now)
    assert outcome["recovered_count"] == 2
    assert set(outcome["usage_ids"]) == {str(brave_id), str(deepseek_id)}

    db.expire_all()
    brave_usage = db.get(ExternalApiUsage, brave_id)
    assert brave_usage is not None
    assert brave_usage.success is False
    assert brave_usage.cost_usd == Decimal("0.005")
    assert brave_usage.usage_metadata["reserved"] is False
    assert brave_usage.usage_metadata["status"] == "unknown"
    assert brave_usage.usage_metadata["billing_rule"] == "per_request"
    assert brave_usage.usage_metadata["failure_billed"] is True
    assert brave_usage.usage_metadata["external_request_count"] == 1
    assert brave_usage.usage_metadata["billed_request_count"] == 1
    assert brave_usage.usage_metadata["final_cost_usd"] == "0.005"
    assert brave_usage.usage_metadata["recovery_reason"] == "reservation_lease_expired"
    assert brave_usage.usage_metadata["recovered_at"]

    deepseek_usage = db.get(ExternalApiUsage, deepseek_id)
    assert deepseek_usage is not None
    assert deepseek_usage.success is False
    assert deepseek_usage.cost_usd == Decimal("0")
    assert deepseek_usage.usage_metadata["reserved"] is False
    assert deepseek_usage.usage_metadata["status"] == "unknown"
    assert deepseek_usage.usage_metadata["billing_rule"] == "success_only"
    assert deepseek_usage.usage_metadata["failure_billed"] is False
    assert deepseek_usage.usage_metadata["external_request_count"] == 1
    assert deepseek_usage.usage_metadata["billed_request_count"] == 0
    assert deepseek_usage.usage_metadata["final_cost_usd"] == "0"
    assert deepseek_usage.usage_metadata["recovery_reason"] == "reservation_lease_expired"

    finalized_usage = db.get(ExternalApiUsage, finalized_id)
    assert finalized_usage is not None
    assert finalized_usage.usage_metadata["status"] == "failed"
    assert finalized_usage.usage_metadata["reserved"] is False
    assert "recovered_at" not in finalized_usage.usage_metadata

    fresh_usage = db.get(ExternalApiUsage, fresh_id)
    assert fresh_usage is not None
    assert fresh_usage.usage_metadata["status"] == "reserved"
    assert fresh_usage.usage_metadata["reserved"] is True
    assert fresh_usage.cost_usd == Decimal("0.005")


def test_recover_stale_search_reservations_respects_timeout_and_is_idempotent(db):
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=0.005,
        external_api_monthly_cost_limit_usd=5.0,
        search_reservation_timeout_minutes=5,
    )
    usage_id = reserve_search_call(db, settings, "brave", run_id=uuid.uuid4(), query="lease test")
    now = utcnow()

    before_timeout = recover_stale_search_reservations(db, settings, now=now)
    assert before_timeout["recovered_count"] == 0
    db.expire_all()
    assert db.get(ExternalApiUsage, usage_id).usage_metadata["reserved"] is True

    after_timeout = recover_stale_search_reservations(db, settings, now=now + timedelta(minutes=6))
    assert after_timeout["recovered_count"] == 1
    again = recover_stale_search_reservations(db, settings, now=now + timedelta(minutes=10))
    assert again["recovered_count"] == 0

    # Brave per_request：unknown 仍按已外发保守占用成本，预算不能被悄悄释放
    usage = db.get(ExternalApiUsage, usage_id)
    assert usage is not None and usage.cost_usd == Decimal("0.005")
    with pytest.raises(ProviderError) as exc:
        reserve_search_call(db, settings, "brave", run_id=uuid.uuid4(), query="over budget")
    assert exc.value.code == "EXTERNAL_API_BUDGET_EXCEEDED"


def test_scheduled_workflow_recovers_stale_search_reservations_even_when_slot_skipped(db):
    settings = _settings(
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=5.0,
    )
    now = utcnow()
    stale_at = now - timedelta(minutes=settings.search_reservation_timeout_minutes + 1)

    first_id = reserve_search_call(db, settings, "brave", run_id=uuid.uuid4(), query="scheduled recover 1")
    first = db.get(ExternalApiUsage, first_id)
    assert first is not None
    first.occurred_at = stale_at
    db.commit()

    outcome = execute_workflow(db, settings, "wf03", trigger="scheduled", now=now)
    assert outcome["executed"] is True
    db.expire_all()
    recovered = db.get(ExternalApiUsage, first_id)
    assert recovered is not None
    assert recovered.usage_metadata["reserved"] is False
    assert recovered.usage_metadata["status"] == "unknown"

    second_id = reserve_search_call(db, settings, "brave", run_id=uuid.uuid4(), query="scheduled recover 2")
    second = db.get(ExternalApiUsage, second_id)
    assert second is not None
    second.occurred_at = stale_at
    db.commit()

    skipped = execute_workflow(db, settings, "wf03", trigger="scheduled", now=now)
    assert skipped["executed"] is False and skipped["reason"] == "ALREADY_EXECUTED"
    db.expire_all()
    recovered_second = db.get(ExternalApiUsage, second_id)
    assert recovered_second is not None
    assert recovered_second.usage_metadata["reserved"] is False
    assert recovered_second.usage_metadata["status"] == "unknown"
