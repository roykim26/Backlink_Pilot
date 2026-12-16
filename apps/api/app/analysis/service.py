from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ai.deepseek import call_deepseek
from app.ai.prompt import build_input
from app.config import Settings
from app.discovery.http import Resolver
from app.fetching.extract import ExtractedPage, FormInfo, LinkInfo
from app.fetching.fetcher import fetch_page
from app.fetching.robots import RobotsResult
from app.models import (
    AiEvaluation,
    BlacklistDomain,
    Domain,
    ExternalApiUsage,
    Opportunity,
    PageSnapshot,
    WhitelistDomain,
)
from app.risk_engine.rules import evaluate_risks
from app.risk_engine.inference import infer_policy
from app.submissions.service import prune_stale_policy_verifications
from app.scoring.model import SCORE_WEIGHTS, band_for_score, score_rules

AI_REJECT_DECISIONS = {"reject", "recommend_reject", "suggest_reject"}
AI_REVIEW_DECISIONS = {"needs_review", "recommend_review"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class EvaluateOutcome:
    opportunity_id: uuid.UUID | None
    status: str
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    page_status: str | None = None
    review_status: str | None = None
    quality_score: int | None = None
    hard_block_reason: str | None = None
    ai_status: str | None = None


def _snapshot_page_from_storage(snapshot: PageSnapshot) -> ExtractedPage:
    data = snapshot.extracted or {}
    links: list[LinkInfo] = []
    for key in ("external_links_sample", "internal_links_sample"):
        for item in data.get(key) or []:
            if not isinstance(item, dict):
                continue
            links.append(
                LinkInfo(
                    href=str(item.get("href") or ""),
                    text=str(item.get("text") or ""),
                    rels=[str(r) for r in (item.get("rels") or [])],
                    is_external=bool(item.get("is_external")),
                )
            )
    forms: list[FormInfo] = []
    for item in data.get("forms") or []:
        if isinstance(item, dict):
            forms.append(FormInfo.from_dict(item))
    return ExtractedPage(
        title=data.get("title") or snapshot.title or "",
        description=data.get("description") or snapshot.description or "",
        language=data.get("language") or snapshot.language,
        meta_robots=data.get("meta_robots") or "",
        canonical_url=data.get("canonical_url"),
        generator=data.get("generator") or "",
        headings=[str(h) for h in (data.get("headings") or [])],
        text=data.get("text_excerpt") or "",
        links=links,
        form_count=int(data.get("form_count") or 0),
        has_contact_link=bool(data.get("has_contact_link")),
        has_about_link=bool(data.get("has_about_link")),
        has_privacy_link=bool(data.get("has_privacy_link")),
        has_login_link=bool(data.get("has_login_link")),
        forms=forms,
        mailto_emails=[str(e) for e in (data.get("mailto_emails") or [])],
        submission_links=[str(u) for u in (data.get("submission_links") or [])],
    )


def _local_month_day_starts(now: datetime, tz_name: str) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tz_name)
    local = now.astimezone(tz)
    day_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    month_local = day_local.replace(day=1)
    return day_local.astimezone(timezone.utc), month_local.astimezone(timezone.utc)


def ai_skip_reason(db: Session, settings: Settings, now: datetime, *, hard_block: bool = False) -> str | None:
    if hard_block:
        return "HARD_BLOCK"
    if not settings.ai_enabled:
        return "AI_DISABLED"
    if not settings.deepseek_api_key:
        return "AI_KEY_MISSING"
    day_start, month_start = _local_month_day_starts(now, settings.app_timezone)
    used_today = int(
        db.scalar(
            select(func.count())
            .select_from(AiEvaluation)
            .where(
                AiEvaluation.provider == "deepseek",
                AiEvaluation.created_at >= day_start,
                AiEvaluation.status.in_(["success", "failed"]),
            )
        )
        or 0
    )
    if settings.ai_daily_request_limit <= 0 or used_today >= settings.ai_daily_request_limit:
        return "AI_DAILY_REQUEST_LIMIT"
    spent_day = db.scalar(
        select(func.coalesce(func.sum(ExternalApiUsage.cost_usd), 0)).where(ExternalApiUsage.occurred_at >= day_start)
    )
    spent_month = db.scalar(
        select(func.coalesce(func.sum(ExternalApiUsage.cost_usd), 0)).where(ExternalApiUsage.occurred_at >= month_start)
    )
    if settings.external_api_daily_cost_limit_usd <= 0 or Decimal(str(spent_day or 0)) >= Decimal(
        str(settings.external_api_daily_cost_limit_usd)
    ):
        return "EXTERNAL_API_BUDGET"
    if settings.external_api_monthly_cost_limit_usd <= 0 or Decimal(str(spent_month or 0)) >= Decimal(
        str(settings.external_api_monthly_cost_limit_usd)
    ):
        return "EXTERNAL_API_BUDGET"
    return None


def _input_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _record_skipped_ai(db: Session, settings: Settings, opportunity: Opportunity, input_payload: dict, reason: str) -> AiEvaluation:
    row = AiEvaluation(
        opportunity_id=opportunity.id,
        provider="deepseek",
        model=settings.deepseek_chat_model,
        prompt_version=settings.ai_prompt_version,
        input_hash=_input_hash(input_payload),
        request={"skipped": True, "reason": reason},
        response={},
        suggestions={"reason": reason},
        confidence=None,
        status="skipped",
        input_tokens=0,
        output_tokens=0,
        cost_usd=Decimal("0"),
    )
    db.add(row)
    return row


async def _run_ai(
    db: Session,
    settings: Settings,
    opportunity: Opportunity,
    page: ExtractedPage,
    rule_result,
    rule_score,
    *,
    host: str,
    now: datetime,
    ai_client: httpx.AsyncClient | None,
    ai_transport: httpx.AsyncBaseTransport | None,
    whitelisted: bool,
    hard_block: bool,
) -> tuple[str, dict | None, float | None, dict | None, str]:
    """Return (ai_status, parsed, confidence, evaluation_info, skip_reason)."""
    input_payload = build_input(
        opportunity,
        page,
        {
            "domain": host,
            "hard_block": rule_result.hard_block,
            "hard_block_reason": rule_result.hard_block_reason,
            "free_status": rule_result.free_status,
            "exchange_status": rule_result.exchange_status,
            "automation_policy": rule_result.automation_policy,
            "risk_flags": rule_result.risk_flags,
            "rule_total": rule_score.total,
            "rule_dimensions": rule_score.dimensions,
        },
        max_chars=settings.ai_max_input_chars,
    )
    reason = ai_skip_reason(db, settings, now, hard_block=hard_block)
    if reason:
        _record_skipped_ai(db, settings, opportunity, input_payload, reason)
        return "skipped", None, None, None, reason

    result = await call_deepseek(settings, input_payload, client=ai_client, transport=ai_transport)
    parsed = result.parsed if result.status == "success" else None
    confidence = result.confidence if result.status == "success" else None
    if result.status == "success" and parsed is not None:
        eval_status = "success"
        suggestions = parsed
    else:
        eval_status = "failed"
        suggestions = {"error": result.error_message, "validation_errors": result.validation_errors}
    response_body = result.response_body if isinstance(result.response_body, dict) else {"error": result.error_message}
    row = AiEvaluation(
        opportunity_id=opportunity.id,
        provider="deepseek",
        model=settings.deepseek_chat_model,
        prompt_version=settings.ai_prompt_version,
        input_hash=_input_hash(input_payload),
        request=result.request_body,
        response=response_body,
        suggestions=suggestions,
        confidence=Decimal(str(confidence)) if confidence is not None else None,
        status=eval_status,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=Decimal(str(result.cost_usd)),
    )
    db.add(row)
    db.flush()
    db.add(
        ExternalApiUsage(
            provider="deepseek",
            operation="evaluate",
            success=result.status == "success",
            units=1,
            cost_usd=Decimal(str(result.cost_usd)),
            usage_metadata={
                "opportunity_id": str(opportunity.id),
                "ai_evaluation_id": str(row.id),
                "error": result.error_message,
            },
        )
    )
    return eval_status, parsed, confidence, {"row_id": str(row.id), "error": result.error_message}, ""


def _clean_ai_flag(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", raw or "").strip("_").upper()
    return ("AI_RISK_" + cleaned) if cleaned else "AI_RISK_FLAG"


def _add_flag(flags: list[str], code: str) -> None:
    if code not in flags:
        flags.append(code)


async def evaluate_opportunity(
    db: Session,
    settings: Settings,
    opportunity_id: uuid.UUID,
    *,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver | None = None,
    now: datetime | None = None,
    ai_client: httpx.AsyncClient | None = None,
    ai_transport: httpx.AsyncBaseTransport | None = None,
    force_fetch: bool = False,
) -> EvaluateOutcome:
    current = now or utcnow()
    opportunity = db.get(Opportunity, opportunity_id)
    if opportunity is None:
        return EvaluateOutcome(opportunity_id, "error", "OPPORTUNITY_NOT_FOUND", "外链机会不存在", False)
    domain = db.get(Domain, opportunity.domain_id)
    host = domain.domain.lower() if domain else ""

    existing_snapshot = None
    if not force_fetch and opportunity.page_status == "fetched":
        existing_snapshot = db.scalar(
            select(PageSnapshot)
            .where(PageSnapshot.opportunity_id == opportunity.id, PageSnapshot.fetch_status == "success")
            .order_by(PageSnapshot.fetched_at.desc())
            .limit(1)
        )

    if existing_snapshot is not None:
        page = _snapshot_page_from_storage(existing_snapshot)
        fetch_status_code = existing_snapshot.http_status
        final_url = existing_snapshot.final_url or existing_snapshot.url
    else:
        owned_client = client is None
        active_client = client
        try:
            if active_client is None:
                active_client = httpx.AsyncClient(
                    timeout=httpx.Timeout(settings.fetch_read_timeout_seconds, connect=settings.fetch_connect_timeout_seconds),
                    trust_env=False,
                )
            robots_cache: dict[str, RobotsResult] = {}
            outcome = await fetch_page(
                db,
                settings,
                opportunity.normalized_url,
                client=active_client,
                resolver=resolver,
                now=current,
                robots_cache=robots_cache,
            )
        finally:
            if owned_client and active_client is not None:
                await active_client.aclose()

        def _apply_failure(db_page_status: str, fetch_status: str, review: str, flag: str | None, hard_reason: str | None = None):
            opportunity.page_status = db_page_status
            if review:
                opportunity.review_status = review
            flags = list(opportunity.risk_flags or [])
            if flag:
                _add_flag(flags, flag)
            opportunity.risk_flags = flags
            if hard_reason is not None:
                opportunity.hard_block_reason = hard_reason
            db.add(
                PageSnapshot(
                    opportunity_id=opportunity.id,
                    url=opportunity.normalized_url,
                    final_url=outcome.final_url,
                    http_status=outcome.status_code,
                    fetch_status=fetch_status,
                    content_hash=None,
                    title=None,
                    description=None,
                    language=None,
                    extracted={"error_code": outcome.error_code, "message": outcome.message},
                    fetched_at=current,
                )
            )
            db.commit()
            db.refresh(opportunity)
            return EvaluateOutcome(
                opportunity_id=opportunity.id,
                status="error",
                error_code=outcome.error_code,
                error_message=outcome.message,
                retryable=False,
                page_status=opportunity.page_status,
                review_status=opportunity.review_status,
                quality_score=opportunity.quality_score,
                hard_block_reason=opportunity.hard_block_reason,
            )

        if outcome.kind != "ok":
            if outcome.retryable:
                db.rollback()
                return EvaluateOutcome(
                    opportunity_id=opportunity.id,
                    status="error",
                    error_code=outcome.error_code,
                    error_message=outcome.message,
                    retryable=True,
                    page_status=opportunity.page_status,
                    review_status=opportunity.review_status,
                    quality_score=opportunity.quality_score,
                    hard_block_reason=opportunity.hard_block_reason,
                )
            if outcome.kind in {"unsafe", "invalid_url"}:
                flag = "UNSAFE_URL" if outcome.kind == "unsafe" else "INVALID_URL"
                review = "rejected" if outcome.kind == "unsafe" else "needs_review"
                return _apply_failure("blocked", "blocked", review, flag, "UNSAFE_URL" if outcome.kind == "unsafe" else None)
            if outcome.kind in {"robots", "blocked", "captcha"}:
                return _apply_failure("blocked", "blocked", "needs_review", outcome.error_code)
            if outcome.kind == "rate_limited":
                return _apply_failure("new" if opportunity.page_status == "new" else opportunity.page_status, "rate_limited", "", outcome.error_code)
            # http_error non-retryable / non_html / other transient-looking errors handled as inaccessible
            return _apply_failure("inaccessible", "inaccessible", "needs_review", outcome.error_code)

        response = outcome.response
        if response is None:
            db.rollback()
            return EvaluateOutcome(opportunity.id, "error", "EMPTY_RESPONSE", "抓取结果为空", True)
        html_text = response.text or ""
        final_url = outcome.final_url or response.url or opportunity.normalized_url
        page = ExtractedPage()
        from app.fetching.extract import extract_html  # local import keeps module import light

        page = extract_html(html_text, final_url or opportunity.normalized_url)
        content_hash = hashlib.sha256(response.content or html_text.encode("utf-8", errors="replace")).hexdigest()
        storage = page.to_storage()
        db.add(
            PageSnapshot(
                opportunity_id=opportunity.id,
                url=opportunity.normalized_url,
                final_url=final_url or opportunity.normalized_url,
                http_status=outcome.status_code,
                fetch_status="success",
                content_hash=content_hash,
                title=page.title[:300] if page.title else None,
                description=page.description[:1000] if page.description else None,
                language=page.language,
                extracted=storage,
                fetched_at=current,
            )
        )
        fetch_status_code = outcome.status_code

    opportunity.page_status = "fetched"
    if page.title:
        opportunity.page_title = page.title[:2000]
    if page.description:
        opportunity.page_description = page.description[:2000]
    if page.language and not opportunity.language:
        opportunity.language = page.language

    active_blacklist = db.scalars(
        select(BlacklistDomain).where(
            or_(BlacklistDomain.expires_at.is_(None), BlacklistDomain.expires_at > current)
        )
    ).all()
    active_whitelist = db.scalars(
        select(WhitelistDomain).where(
            or_(WhitelistDomain.expires_at.is_(None), WhitelistDomain.expires_at > current)
        )
    ).all()
    risk = evaluate_risks(
        opportunity,
        page,
        host=host,
        blacklist_entries=active_blacklist,
        whitelist_entries=active_whitelist,
        now=current,
    )
    whitelisted = "WHITELISTED" in risk.risk_flags
    assessment = None
    if risk.hard_block:
        effective_risk = risk
    else:
        assessment = infer_policy(opportunity, page, host=host, risk=risk)
        effective_risk = replace(
            risk,
            free_status=assessment.free_status,
            exchange_status=assessment.exchange_status,
            automation_policy=assessment.automation_policy,
        )
    rule_score = score_rules(
        opportunity,
        page,
        free_status=effective_risk.free_status,
        exchange_status=effective_risk.exchange_status,
        automation_policy=effective_risk.automation_policy,
        hard_block=risk.hard_block,
        whitelisted=whitelisted,
        risk_flags=risk.risk_flags,
    )

    flags = list(risk.risk_flags)
    uncertainties: list[str] = []

    if risk.hard_block:
        opportunity.free_status = effective_risk.free_status
        opportunity.exchange_status = effective_risk.exchange_status
        opportunity.automation_policy = effective_risk.automation_policy
        opportunity.risk_flags = flags
        opportunity.review_status = "rejected"
        opportunity.hard_block_reason = risk.hard_block_reason
        ai_status, parsed, ai_conf, _ai_info, ai_reason = await _run_ai(
            db,
            settings,
            opportunity,
            page,
            effective_risk,
            rule_score,
            host=host,
            now=current,
            ai_client=ai_client,
            ai_transport=ai_transport,
            whitelisted=whitelisted,
            hard_block=True,
        )
        final_total = 0.0
        ai_total = None
        ai_decision = None
    else:
        assert assessment is not None
        opportunity.opportunity_type = assessment.opportunity_type
        opportunity.submission_method = assessment.submission_method
        opportunity.free_status = effective_risk.free_status
        opportunity.exchange_status = effective_risk.exchange_status
        opportunity.automation_policy = effective_risk.automation_policy
        opportunity.risk_flags = list(flags)
        opportunity.hard_block_reason = None
        uncertainties.extend(assessment.uncertainties)
        policy_items = assessment.items
        if any(
            policy_items.get(field, {}).get("status") != "explicit"
            for field in ("free_status", "exchange_status", "automation_policy", "submission_method")
        ):
            # 机器推断/默认策略都不是人工核实；缺少明确页面依据时保持待人工调研。
            needs_review = True
        else:
            needs_review = bool(uncertainties)

        ai_status, parsed, ai_conf, _ai_info, ai_reason = await _run_ai(
            db,
            settings,
            opportunity,
            page,
            effective_risk,
            rule_score,
            host=host,
            now=current,
            ai_client=ai_client,
            ai_transport=ai_transport,
            whitelisted=whitelisted,
            hard_block=False,
        )
        ai_total = None
        ai_decision = None
        if ai_status == "success" and parsed is not None:
            ai_total = float(parsed["total_score"])
            ai_decision = parsed.get("decision")
            confidence = float(ai_conf or 0.0)
            if confidence < settings.ai_min_confidence:
                _add_flag(flags, "AI_LOW_CONFIDENCE")
                needs_review = True
            if parsed.get("hard_block") or ai_decision in AI_REJECT_DECISIONS:
                _add_flag(flags, "AI_SUGGESTED_REJECT" if ai_decision in AI_REJECT_DECISIONS else "AI_SUGGESTED_HARD_BLOCK")
                needs_review = True
            if parsed.get("free_status") == "paid":
                _add_flag(flags, "AI_FLAGGED_PAID")
                needs_review = True
                if effective_risk.free_status == "free":
                    _add_flag(flags, "AI_CONFLICT_FREE_STATUS")
            if parsed.get("exchange_status") == "exchange_required":
                _add_flag(flags, "AI_FLAGGED_EXCHANGE_REQUIRED")
                needs_review = True
                if effective_risk.exchange_status == "no_exchange":
                    _add_flag(flags, "AI_CONFLICT_EXCHANGE_STATUS")
            if parsed.get("automation_policy") == "prohibited":
                _add_flag(flags, "AI_FLAGGED_AUTOMATION_PROHIBITED")
                needs_review = True
                if effective_risk.automation_policy == "allowed":
                    _add_flag(flags, "AI_CONFLICT_AUTOMATION_POLICY")
            if ai_decision in AI_REVIEW_DECISIONS:
                needs_review = True
            for raw_flag in parsed.get("risk_flags") or []:
                _add_flag(flags, _clean_ai_flag(str(raw_flag)))
                needs_review = True
        elif ai_status == "failed":
            _add_flag(flags, "AI_FAILED")
            needs_review = True

        opportunity.risk_flags = list(flags)
        opportunity.review_status = "needs_review" if needs_review else "pending"
        final_total = ai_total if ai_total is not None else rule_score.total
        final_total = max(0.0, min(100.0, float(final_total)))

    final_total = round(max(0.0, min(100.0, float(final_total))), 2)
    prune_stale_policy_verifications(opportunity)
    band, band_label = band_for_score(final_total)
    opportunity.quality_score = int(round(final_total))
    opportunity.score_breakdown = {
        "scoring_version": "rule-v1",
        "weights": SCORE_WEIGHTS,
        "rule_total": round(rule_score.total, 2),
        "rule_dimensions": rule_score.dimensions,
        "rule_notes": rule_score.notes,
        "ai_total": round(ai_total, 2) if ai_total is not None else None,
        "ai_confidence": ai_conf,
        "ai_status": ai_status,
        "ai_decision": ai_decision,
        "ai_skip_reason": ai_reason or None,
        "final_total": final_total,
        "band": band,
        "band_label": band_label,
        "recommended_action": band,
        "requires_human_review": opportunity.review_status == "needs_review",
        "auto_approved": False,
        "uncertainties": uncertainties,
        "whitelisted": whitelisted,
        "hard_block": bool(risk.hard_block),
        "hard_block_reason": risk.hard_block_reason,
        "risk_evidence": risk.evidence[:20],
        "policy_assessment": (
            assessment.to_dict()
            if assessment is not None
            else {
                "version": "policy-auto-v1",
                "decision": "blocked",
                "items": {},
                "uncertainties": [],
                "notes": ["硬性规则命中，不进行自动状态推断"],
            }
        ),
        "evaluated_at": current.isoformat(),
        "prompt_version": settings.ai_prompt_version,
    }
    db.commit()
    db.refresh(opportunity)
    return EvaluateOutcome(
        opportunity_id=opportunity.id,
        status="evaluated",
        error_code=None,
        error_message=None,
        retryable=False,
        page_status=opportunity.page_status,
        review_status=opportunity.review_status,
        quality_score=opportunity.quality_score,
        hard_block_reason=opportunity.hard_block_reason,
        ai_status=ai_status,
    )
