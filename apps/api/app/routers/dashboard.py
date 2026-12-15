from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.deps import AuthContext, get_current_auth, utcnow
from app.models import Backlink, Job, NotificationLog, Opportunity, Submission
from app.schemas import (
    ChannelConversionStat,
    DashboardSummaryResponse,
    WeeklyTrendPoint,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse, summary="运营概览（全部来自真实数据库，无演示数据）")
def dashboard_summary(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
) -> DashboardSummaryResponse:
    now = utcnow()
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    local_now = now.astimezone(tz)
    today_start_local = datetime.combine(local_now.date(), time.min, tzinfo=tz)
    days = [today_start_local.date() - timedelta(days=offset) for offset in range(6, -1, -1)]
    week_start_utc = datetime.combine(days[0], time.min, tzinfo=tz).astimezone(timezone.utc)

    total_opportunities = int(db.scalar(select(func.count()).select_from(Opportunity)) or 0)
    new_opportunities_7d = int(
        db.scalar(
            select(func.count()).select_from(Opportunity).where(Opportunity.discovered_at >= week_start_utc)
        )
        or 0
    )
    pending_review_count = int(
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
    approved_ids = set(
        db.scalars(select(Opportunity.id).where(Opportunity.review_status == "approved")).all()
    )
    submitted_opportunity_ids = set(
        db.scalars(
            select(Submission.opportunity_id).where(
                Submission.submission_status.in_(("submitted", "pending", "accepted"))
            )
        ).all()
    )
    approved_awaiting_prep_count = len(approved_ids - submitted_opportunity_ids)

    submitted_awaiting_feedback_count = int(
        db.scalar(
            select(func.count())
            .select_from(Submission)
            .where(
                Submission.submission_status.in_(("submitted", "pending")),
                Submission.response_status == "none",
            )
        )
        or 0
    )
    total_backlinks = int(db.scalar(select(func.count()).select_from(Backlink)) or 0)
    link_counts = {
        str(key): int(count)
        for key, count in db.execute(
            select(Backlink.link_status, func.count()).group_by(Backlink.link_status)
        ).all()
    }
    verified_active_links = link_counts.get("active", 0)
    missing_links = link_counts.get("missing", 0) + link_counts.get("inaccessible", 0)
    uncertain_links = link_counts.get("uncertain", 0) + link_counts.get("redirected", 0)
    invalid_or_uncertain_links = missing_links + uncertain_links

    discovered_rows = db.scalars(
        select(Opportunity.discovered_at).where(Opportunity.discovered_at >= week_start_utc)
    ).all()
    bucket = {day.isoformat(): 0 for day in days}
    for discovered_at in discovered_rows:
        if discovered_at is None:
            continue
        key = discovered_at.astimezone(tz).date().isoformat()
        if key in bucket:
            bucket[key] += 1
    weekly_new_trend = [WeeklyTrendPoint(date=day.isoformat(), count=bucket[day.isoformat()]) for day in days]

    channel_rows = db.execute(
        select(Opportunity.discovery_source, Opportunity.review_status, func.count())
        .group_by(Opportunity.discovery_source, Opportunity.review_status)
    ).all()
    channel_map: dict[str, dict[str, int]] = {}
    for source, status, count in channel_rows:
        entry = channel_map.setdefault(str(source or "unknown"), {"total": 0, "approved": 0, "rejected": 0, "pending": 0})
        entry["total"] += int(count)
        if status == "approved":
            entry["approved"] += int(count)
        elif status == "rejected":
            entry["rejected"] += int(count)
        else:
            entry["pending"] += int(count)
    channel_conversion = [
        ChannelConversionStat(
            discovery_source=source,
            total=data["total"],
            approved=data["approved"],
            rejected=data["rejected"],
            pending=data["pending"],
            approval_rate=round(data["approved"] / data["total"], 4) if data["total"] else 0.0,
        )
        for source, data in sorted(channel_map.items())
    ]

    applications_total = int(db.scalar(select(func.count()).select_from(Submission)) or 0)
    applications_submitted = int(
        db.scalar(
            select(func.count())
            .select_from(Submission)
            .where(Submission.submission_status.in_(("submitted", "pending", "accepted", "rejected")))
        )
        or 0
    )
    applications_accepted = int(
        db.scalar(
            select(func.count())
            .select_from(Submission)
            .where(
                (Submission.submission_status == "accepted") | (Submission.response_status == "accepted")
            )
        )
        or 0
    )
    application_success_rate = round(applications_accepted / applications_submitted, 4) if applications_submitted else 0.0

    failed_jobs_7d = int(
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == "failed", Job.updated_at >= week_start_utc)
        )
        or 0
    )
    notifications_total = int(db.scalar(select(func.count()).select_from(NotificationLog)) or 0)
    return DashboardSummaryResponse(
        generated_at=now,
        new_opportunities_7d=new_opportunities_7d,
        total_opportunities=total_opportunities,
        pending_review_count=pending_review_count,
        approved_awaiting_prep_count=approved_awaiting_prep_count,
        submitted_awaiting_feedback_count=submitted_awaiting_feedback_count,
        verified_active_links=verified_active_links,
        missing_links=missing_links,
        uncertain_links=uncertain_links,
        invalid_or_uncertain_links=invalid_or_uncertain_links,
        total_backlinks=total_backlinks,
        weekly_new_trend=weekly_new_trend,
        channel_conversion=channel_conversion,
        applications_total=applications_total,
        applications_submitted=applications_submitted,
        applications_accepted=applications_accepted,
        application_success_rate=application_success_rate,
        failed_jobs_7d=failed_jobs_7d,
        unread_notifications=notifications_total,
    )
