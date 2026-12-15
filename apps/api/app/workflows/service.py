"""Sprint 5: idempotent workflow orchestration endpoints (n8n WF-01 .. WF-06).

Every workflow is safe to re-run: DiscoveryRuns / jobs are de-duplicated and
daily/weekly notifications are keyed by local date or ISO week.
"""
from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import Settings
from app.discovery.providers.base import ProviderError
from app.discovery.service import (
    check_search_allowed,
    enqueue_evaluate_job,
    parse_url_list,
    resolve_provider_detail,
)
from app.models import (
    AiEvaluation,
    Backlink,
    DiscoveryRun,
    DiscoveryRunItem,
    ExternalApiUsage,
    Job,
    Keyword,
    LinkCheck,
    NotificationLog,
    Opportunity,
    Submission,
)

ACTOR_LABEL = "n8n"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _tz(settings: Settings) -> ZoneInfo:
    try:
        return ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001 - bad tz falls back to UTC
        return ZoneInfo("UTC")


def local_day_bounds(settings: Settings, now: datetime) -> tuple[datetime, datetime, str]:
    local_now = now.astimezone(_tz(settings))
    day_start = datetime.combine(local_now.date(), time.min, tzinfo=_tz(settings)).astimezone(timezone.utc)
    day_end = day_start + timedelta(days=1)
    return day_start, day_end, local_now.date().isoformat()


def _audit(
    db: Session,
    *,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    record_audit(
        db,
        action=action,
        actor_id=None,
        actor_label=ACTOR_LABEL,
        entity_type=entity_type,
        entity_id=entity_id,
        after=after,
    )


def _notification_exists(db: Session, event_type: str, field: str, value: str) -> bool:
    return db.scalar(
        select(NotificationLog.id).where(
            NotificationLog.event_type == event_type,
            NotificationLog.payload_summary[field].astext == value,
        )
    ) is not None


def run_wf01_daily_discovery(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    day_start, day_end, date_str = local_day_bounds(settings, current)
    local_weekday = current.astimezone(_tz(settings)).weekday()
    keywords = db.scalars(
        select(Keyword).where(Keyword.enabled.is_(True)).order_by(Keyword.priority.desc(), Keyword.created_at.asc())
    ).all()
    seed_urls = parse_url_list(settings.seed_urls)
    feed_urls = parse_url_list(settings.rss_feed_urls)

    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seed_scheduled_today = False

    if settings.seed_enabled and seed_urls:
        seed_scheduled_today = db.scalar(
            select(DiscoveryRun.id).where(
                DiscoveryRun.provider == "seed",
                DiscoveryRun.started_at >= day_start,
                DiscoveryRun.started_at < day_end,
            )
        ) is not None

    def choose_provider(keyword: Keyword) -> tuple[str, str] | None:
        if settings.search_provider in {"deepseek", "brave"}:
            return "search_api", resolve_provider_detail("search_api", settings)
        if settings.rss_enabled and feed_urls:
            return "rss", resolve_provider_detail("rss", settings)
        if settings.seed_enabled and seed_urls and not seed_scheduled_today:
            return "seed", resolve_provider_detail("seed", settings)
        return None

    for keyword in keywords:
        if keyword.run_frequency == "manual":
            skipped.append({"keyword_id": str(keyword.id), "reason": "MANUAL_FREQUENCY"})
            continue
        if keyword.run_frequency == "weekly" and local_weekday != 0:
            skipped.append({"keyword_id": str(keyword.id), "reason": "WEEKLY_NOT_SCHEDULED_TODAY"})
            continue
        existing_keyword_run = db.scalar(
            select(DiscoveryRun.id).where(
                DiscoveryRun.started_at >= day_start,
                DiscoveryRun.started_at < day_end,
                DiscoveryRun.run_metadata["request"]["keyword_id"].astext == str(keyword.id),
            )
        )
        if existing_keyword_run is not None:
            skipped.append({"keyword_id": str(keyword.id), "reason": "ALREADY_RUN_TODAY"})
            continue
        chosen = choose_provider(keyword)
        if chosen is None:
            if settings.seed_enabled and seed_urls and seed_scheduled_today:
                skipped.append({"keyword_id": str(keyword.id), "reason": "SEED_ALREADY_RUN_TODAY"})
            else:
                skipped.append({"keyword_id": str(keyword.id), "reason": "NO_PROVIDER_CONFIGURED"})
            continue
        provider_kind, provider_detail = chosen
        query = keyword.keyword if provider_kind in {"search_api", "rss"} else None
        request_spec: dict[str, Any] = {
            "provider": provider_kind,
            "query": query,
            "language": keyword.language,
            "country_code": keyword.country_code,
            "category": keyword.category,
            "keyword_id": str(keyword.id),
            "max_items": settings.discovery_max_items_per_run,
        }
        if provider_kind == "seed":
            request_spec["seed_urls"] = seed_urls
        elif provider_kind == "rss":
            request_spec["feed_urls"] = feed_urls
        if provider_kind == "search_api":
            try:
                if not query:
                    raise ProviderError("QUERY_REQUIRED", "搜索 API 需要关键词", retryable=False)
                check_search_allowed(db, settings, provider_detail)
            except ProviderError as exc:
                errors.append({"keyword_id": str(keyword.id), "code": exc.code, "message": exc.message})
                continue
        run = DiscoveryRun(
            provider=provider_kind,
            query=query,
            language=keyword.language,
            country_code=keyword.country_code,
            started_at=current,
            status="queued",
            run_metadata={
                "request": request_spec,
                "provider_detail": provider_detail,
                "keyword_id": str(keyword.id),
                "requested_by": ACTOR_LABEL,
                "workflow": "wf01",
                "date": date_str,
            },
        )
        db.add(run)
        db.flush()
        db.add(
            Job(
                job_type="discover_run",
                payload={"run_id": str(run.id), "workflow": "wf01"},
                status="queued",
                priority=100,
                max_attempts=settings.job_max_attempts,
                scheduled_at=current,
            )
        )
        _audit(
            db,
            action="workflow.wf01.discovery_created",
            entity_type="discovery_run",
            entity_id=str(run.id),
            after={"provider": provider_kind, "keyword_id": str(keyword.id), "date": date_str},
        )
        created.append({"run_id": str(run.id), "provider": provider_kind, "keyword_id": str(keyword.id)})
        if provider_kind == "seed":
            seed_scheduled_today = True
    db.commit()
    return {
        "workflow": "wf01",
        "date": date_str,
        "created_count": len(created),
        "created": created,
        "skipped": skipped,
        "errors": errors,
    }


def run_wf02_enqueue_evaluations(db: Session, settings: Settings, *, limit: int = 50, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    candidates = db.scalars(
        select(Opportunity)
        .where(
            Opportunity.review_status.in_(("pending", "needs_review")),
            Opportunity.quality_score.is_(None),
            Opportunity.hard_block_reason.is_(None),
        )
        .order_by(Opportunity.discovered_at.asc(), Opportunity.id.asc())
        .limit(max(1, min(limit, 500)))
    ).all()
    enqueued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for opportunity in candidates:
        job = enqueue_evaluate_job(db, settings, opportunity, priority=80, now=current)
        if job is None:
            skipped.append({"opportunity_id": str(opportunity.id), "reason": "ALREADY_QUEUED"})
            continue
        enqueued.append({"opportunity_id": str(opportunity.id), "job_id": str(job.id)})
    _audit(
        db,
        action="workflow.wf02.evaluations_enqueued",
        entity_type="workflow",
        entity_id="wf02",
        after={"enqueued": len(enqueued), "skipped": len(skipped)},
    )
    db.commit()
    return {"workflow": "wf02", "enqueued_count": len(enqueued), "enqueued": enqueued, "skipped": skipped}


def run_wf03_notify_pending(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    _, _, date_str = local_day_bounds(settings, current)
    if _notification_exists(db, "pending_review_summary", "date", date_str):
        return {"workflow": "wf03", "date": date_str, "created": False, "reason": "ALREADY_NOTIFIED_TODAY"}
    pending_filter = (
        Opportunity.review_status.in_(("pending", "needs_review")),
        Opportunity.hard_block_reason.is_(None),
    )
    pending_count = int(db.scalar(select(func.count()).select_from(Opportunity).where(*pending_filter)) or 0)
    high_score_count = int(
        db.scalar(
            select(func.count()).select_from(Opportunity).where(*pending_filter, Opportunity.quality_score >= 70)
        )
        or 0
    )
    rows = db.scalars(
        select(Opportunity)
        .where(*pending_filter)
        .order_by(Opportunity.quality_score.desc().nullslast(), Opportunity.discovered_at.desc())
        .limit(10)
    ).all()
    items = [
        {
            "opportunity_id": str(o.id),
            "url": o.normalized_url,
            "title": o.page_title,
            "quality_score": o.quality_score,
            "review_status": o.review_status,
        }
        for o in rows
    ]
    notification = NotificationLog(
        channel="in_app",
        target=None,
        event_type="pending_review_summary",
        payload_summary={
            "date": date_str,
            "pending_count": pending_count,
            "high_score_count": high_score_count,
            "items": items,
            "link": "/opportunities",
            "message": f"待审核机会 {pending_count} 条（高分 {high_score_count} 条），仅提醒复核，不会自动批准。",
        },
        status="recorded",
    )
    db.add(notification)
    _audit(
        db,
        action="workflow.wf03.notified",
        entity_type="workflow",
        entity_id="wf03",
        after={"date": date_str, "pending_count": pending_count, "high_score_count": high_score_count},
    )
    db.commit()
    return {
        "workflow": "wf03",
        "date": date_str,
        "created": True,
        "notification_id": str(notification.id),
        "pending_count": pending_count,
        "high_score_count": high_score_count,
    }


def run_wf04_followup_reminders(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    _, _, date_str = local_day_bounds(settings, current)
    cutoff = current - timedelta(days=settings.followup_wait_days)
    due_conditions = or_(
        Submission.follow_up_at <= current,
        (Submission.follow_up_at.is_(None)) & (Submission.submitted_at.is_not(None)) & (Submission.submitted_at <= cutoff),
    )
    rows = db.scalars(
        select(Submission)
        .where(
            Submission.submission_status.in_(("submitted", "pending")),
            Submission.response_status == "none",
            due_conditions,
        )
        .order_by(Submission.submitted_at.asc(), Submission.id.asc())
    ).all()
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for submission in rows:
        if _notification_exists(db, "submission_followup_reminder", "submission_id", str(submission.id)) and _notification_date_exists(db, str(submission.id), date_str):
            skipped.append({"submission_id": str(submission.id), "reason": "ALREADY_NOTIFIED_TODAY"})
            continue
        due_reason = "follow_up_at" if submission.follow_up_at and submission.follow_up_at <= current else "wait_days"
        notification = NotificationLog(
            channel="in_app",
            target=None,
            event_type="submission_followup_reminder",
            payload_summary={
                "date": date_str,
                "submission_id": str(submission.id),
                "opportunity_id": str(submission.opportunity_id),
                "subject": submission.subject,
                "submission_status": submission.submission_status,
                "target_submission_url": submission.target_submission_url,
                "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
                "follow_up_at": submission.follow_up_at.isoformat() if submission.follow_up_at else None,
                "due_reason": due_reason,
                "link": "/submissions",
                "message": "申请等待反馈超时，请人工查看并决定是否跟进（系统不会自动发送催促邮件）。",
            },
            status="recorded",
        )
        db.add(notification)
        created.append({"submission_id": str(submission.id), "notification_id": str(notification.id)})
    _audit(
        db,
        action="workflow.wf04.reminders_created",
        entity_type="workflow",
        entity_id="wf04",
        after={"date": date_str, "created": len(created), "skipped": len(skipped)},
    )
    db.commit()
    return {
        "workflow": "wf04",
        "date": date_str,
        "eligible_count": len(rows),
        "created_count": len(created),
        "created": created,
        "skipped": skipped,
    }


def _notification_date_exists(db: Session, submission_id: str, date_str: str) -> bool:
    return db.scalar(
        select(NotificationLog.id).where(
            NotificationLog.event_type == "submission_followup_reminder",
            NotificationLog.payload_summary["submission_id"].astext == submission_id,
            NotificationLog.payload_summary["date"].astext == date_str,
        )
    ) is not None


def run_wf05_enqueue_due_link_checks(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    cutoff = current - timedelta(days=settings.link_verify_interval_days)
    rows = db.scalars(
        select(Backlink)
        .where(or_(Backlink.last_checked_at.is_(None), Backlink.last_checked_at <= cutoff))
        .order_by(Backlink.last_checked_at.asc().nullsfirst(), Backlink.created_at.asc())
    ).all()
    enqueued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for backlink in rows:
        active = db.scalar(
            select(Job)
            .where(
                Job.job_type == "check_link",
                Job.status.in_(("queued", "running")),
                Job.payload["backlink_id"].astext == str(backlink.id),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        if active is not None:
            skipped.append({"backlink_id": str(backlink.id), "reason": "ALREADY_QUEUED", "job_id": str(active.id)})
            continue
        job = Job(
            job_type="check_link",
            payload={"backlink_id": str(backlink.id), "scheduled_by": "wf05"},
            status="queued",
            priority=60,
            max_attempts=settings.job_max_attempts,
            scheduled_at=current,
        )
        db.add(job)
        db.flush()
        enqueued.append({"backlink_id": str(backlink.id), "job_id": str(job.id)})
    _audit(
        db,
        action="workflow.wf05.link_checks_enqueued",
        entity_type="workflow",
        entity_id="wf05",
        after={"eligible": len(rows), "enqueued": len(enqueued), "skipped": len(skipped)},
    )
    db.commit()
    return {
        "workflow": "wf05",
        "eligible_count": len(rows),
        "enqueued_count": len(enqueued),
        "enqueued": enqueued,
        "skipped": skipped,
    }


def _count_by(db: Session, column, model, *conditions) -> dict[str, int]:
    rows = db.execute(select(column, func.count()).select_from(model).where(*conditions).group_by(column)).all()
    return {str(key if key is not None else "unknown"): int(count) for key, count in rows}


def build_wf06_weekly_report(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    period_start = current - timedelta(days=7)
    local_now = current.astimezone(_tz(settings))
    iso = local_now.isocalendar()
    week_key = f"{iso.year}-W{iso.week:02d}"

    discovery_rows = db.execute(
        select(DiscoveryRunItem.is_new, func.count())
        .where(DiscoveryRunItem.created_at >= period_start, DiscoveryRunItem.created_at <= current)
        .group_by(DiscoveryRunItem.is_new)
    ).all()
    new_discovered = sum(int(c) for is_new, c in discovery_rows if is_new)
    duplicates = sum(int(c) for is_new, c in discovery_rows if not is_new)
    runs_by_status = _count_by(db, DiscoveryRun.status, DiscoveryRun, DiscoveryRun.started_at >= period_start, DiscoveryRun.started_at <= current)

    opp_period_filter = (Opportunity.discovered_at >= period_start, Opportunity.discovered_at <= current)
    opportunities_new = int(db.scalar(select(func.count()).select_from(Opportunity).where(*opp_period_filter)) or 0)
    by_category = _count_by(db, func.coalesce(Opportunity.category, "uncategorized"), Opportunity, *opp_period_filter)
    by_type = _count_by(db, Opportunity.opportunity_type, Opportunity, *opp_period_filter)
    review_pending_current = int(
        db.scalar(
            select(func.count())
            .select_from(Opportunity)
            .where(
                Opportunity.review_status.in_(("pending", "needs_review")),
                Opportunity.hard_block_reason.is_(None),
            )
        )
        or 0
    )
    approved_period = int(
        db.scalar(
            select(func.count())
            .select_from(Opportunity)
            .where(
                Opportunity.review_status == "approved",
                Opportunity.reviewed_at >= period_start,
                Opportunity.reviewed_at <= current,
            )
        )
        or 0
    )
    rejected_period = int(
        db.scalar(
            select(func.count())
            .select_from(Opportunity)
            .where(
                Opportunity.review_status == "rejected",
                Opportunity.reviewed_at >= period_start,
                Opportunity.reviewed_at <= current,
            )
        )
        or 0
    )

    subs_period = _count_by(
        db,
        Submission.submission_status,
        Submission,
        Submission.created_at >= period_start,
        Submission.created_at <= current,
    )
    response_period = _count_by(
        db,
        Submission.response_status,
        Submission,
        Submission.created_at >= period_start,
        Submission.created_at <= current,
    )
    submissions_current = _count_by(db, Submission.submission_status, Submission)

    links_current = _count_by(db, Backlink.link_status, Backlink)
    links_new = int(
        db.scalar(
            select(func.count())
            .select_from(Backlink)
            .where(Backlink.created_at >= period_start, Backlink.created_at <= current)
        )
        or 0
    )
    checks_period = int(
        db.scalar(
            select(func.count())
            .select_from(LinkCheck)
            .where(LinkCheck.checked_at >= period_start, LinkCheck.checked_at <= current)
        )
        or 0
    )

    failed_jobs = int(
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == "failed", Job.updated_at >= period_start, Job.updated_at <= current)
        )
        or 0
    )
    failed_job_rows = db.scalars(
        select(Job)
        .where(Job.status == "failed", Job.updated_at >= period_start, Job.updated_at <= current)
        .order_by(Job.updated_at.desc())
        .limit(10)
    ).all()

    api_rows = db.execute(
        select(
            ExternalApiUsage.provider,
            func.coalesce(func.sum(ExternalApiUsage.units), 0),
            func.coalesce(func.sum(ExternalApiUsage.cost_usd), 0),
        )
        .where(ExternalApiUsage.occurred_at >= period_start, ExternalApiUsage.occurred_at <= current)
        .group_by(ExternalApiUsage.provider)
    ).all()
    external_api = [
        {"provider": provider, "units": int(units or 0), "cost_usd": float(cost or 0)}
        for provider, units, cost in api_rows
    ]
    ai_count = int(
        db.scalar(
            select(func.count())
            .select_from(AiEvaluation)
            .where(AiEvaluation.created_at >= period_start, AiEvaluation.created_at <= current)
        )
        or 0
    )
    ai_cost = float(
        db.scalar(
            select(func.coalesce(func.sum(AiEvaluation.cost_usd), 0)).where(
                AiEvaluation.created_at >= period_start, AiEvaluation.created_at <= current
            )
        )
        or 0
    )

    return {
        "workflow": "wf06",
        "week": week_key,
        "period_start": period_start.isoformat(),
        "period_end": current.isoformat(),
        "generated_at": current.isoformat(),
        "discovery": {
            "new_count": int(new_discovered),
            "duplicate_count": int(duplicates),
            "runs_by_status": runs_by_status,
        },
        "opportunities": {
            "new_count": opportunities_new,
            "by_category": by_category,
            "by_type": by_type,
            "pending_review_current": review_pending_current,
            "approved_in_period": approved_period,
            "rejected_in_period": rejected_period,
        },
        "submissions": {
            "created_in_period": int(sum(subs_period.values())),
            "by_status_in_period": subs_period,
            "by_response_in_period": response_period,
            "current_by_status": submissions_current,
        },
        "backlinks": {
            "current_by_status": links_current,
            "new_in_period": links_new,
            "checks_in_period": checks_period,
            "active": int(links_current.get("active", 0)),
            "missing": int(links_current.get("missing", 0)),
            "redirected": int(links_current.get("redirected", 0)),
            "inaccessible": int(links_current.get("inaccessible", 0)),
            "uncertain": int(links_current.get("uncertain", 0)),
        },
        "failed_jobs": {
            "count": failed_jobs,
            "items": [
                {
                    "job_id": str(job.id),
                    "job_type": job.job_type,
                    "attempts": job.attempts,
                    "last_error": job.last_error,
                    "updated_at": job.updated_at.isoformat() if job.updated_at else None,
                }
                for job in failed_job_rows
            ],
        },
        "external_api": external_api,
        "ai_evaluations": {"count": ai_count, "cost_usd": ai_cost},
    }


def run_wf06_weekly_report_notify(db: Session, settings: Settings, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or utcnow()
    report = build_wf06_weekly_report(db, settings, now=current)
    week_key = report["week"]
    if _notification_exists(db, "weekly_report", "week", week_key):
        return {"workflow": "wf06", "week": week_key, "created": False, "reason": "ALREADY_NOTIFIED_THIS_WEEK", "report": report}
    summary = {
        "week": week_key,
        "date": current.astimezone(_tz(settings)).date().isoformat(),
        "new_discovered": report["discovery"]["new_count"],
        "duplicates": report["discovery"]["duplicate_count"],
        "pending_review": report["opportunities"]["pending_review_current"],
        "approved_in_period": report["opportunities"]["approved_in_period"],
        "rejected_in_period": report["opportunities"]["rejected_in_period"],
        "submissions_created": report["submissions"]["created_in_period"],
        "links_active": report["backlinks"]["active"],
        "links_missing": report["backlinks"]["missing"],
        "links_redirected": report["backlinks"]["redirected"],
        "links_inaccessible": report["backlinks"]["inaccessible"],
        "links_uncertain": report["backlinks"]["uncertain"],
        "failed_jobs": report["failed_jobs"]["count"],
        "external_api_cost_usd": float(sum(item["cost_usd"] for item in report["external_api"])),
        "ai_cost_usd": report["ai_evaluations"]["cost_usd"],
        "link": "/dashboard",
        "message": f"第 {week_key} 周运营报告：新发现 {report['discovery']['new_count']} 条，待审核 {report['opportunities']['pending_review_current']} 条，有效外链 {report['backlinks']['active']} 条。",
    }
    notification = NotificationLog(
        channel="in_app",
        target=None,
        event_type="weekly_report",
        payload_summary=summary,
        status="recorded",
    )
    db.add(notification)
    _audit(
        db,
        action="workflow.wf06.notified",
        entity_type="workflow",
        entity_id="wf06",
        after={"week": week_key, "new_discovered": summary["new_discovered"]},
    )
    db.commit()
    return {"workflow": "wf06", "week": week_key, "created": True, "notification_id": str(notification.id), "summary": summary, "report": report}