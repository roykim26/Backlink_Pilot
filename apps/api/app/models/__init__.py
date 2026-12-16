from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric,
    Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'operator', 'viewer')", name="ck_users_role"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'operator'"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_id", "user_id"),
        Index("ix_user_sessions_expires_at", "expires_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    csrf_secret: Mapped[str] = mapped_column(Text, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginRateLimit(TimestampMixin, Base):
    __tablename__ = "login_rate_limits"
    __table_args__ = (
        CheckConstraint("scope IN ('ip', 'ip_account', 'account')", name="ck_login_rate_limits_scope"),
        UniqueConstraint("scope", "subject", name="uq_login_rate_limits_scope_subject"),
        Index("ix_login_rate_limits_locked_until", "locked_until"),
        Index("ix_login_rate_limits_updated_at", "updated_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Domain(TimestampMixin, Base):
    __tablename__ = "domains"
    __table_args__ = (
        CheckConstraint("domain_status IN ('active', 'blocked', 'unknown')", name="ck_domains_status"),
        Index("ix_domains_registrable_domain", "registrable_domain"),
        Index("ix_domains_domain_status", "domain_status"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    domain: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    registrable_domain: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    primary_language: Mapped[str | None] = mapped_column(Text)
    domain_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Opportunity(TimestampMixin, Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        CheckConstraint("opportunity_type IN ('directory', 'resource_page', 'editorial', 'community', 'product_listing', 'other')", name="ck_opportunities_type"),
        CheckConstraint("discovery_source IN ('search_api', 'rss', 'seed', 'csv', 'competitor_research')", name="ck_opportunities_discovery_source"),
        CheckConstraint("page_status IN ('new', 'fetched', 'inaccessible', 'blocked')", name="ck_opportunities_page_status"),
        CheckConstraint("review_status IN ('pending', 'approved', 'rejected', 'needs_review')", name="ck_opportunities_review_status"),
        CheckConstraint("quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)", name="ck_opportunities_quality_score"),
        CheckConstraint("free_status IN ('free', 'paid', 'unknown')", name="ck_opportunities_free_status"),
        CheckConstraint("exchange_status IN ('no_exchange', 'exchange_required', 'unknown')", name="ck_opportunities_exchange_status"),
        CheckConstraint("automation_policy IN ('allowed', 'prohibited', 'unknown', 'manual_only')", name="ck_opportunities_automation_policy"),
        CheckConstraint("submission_method IS NULL OR submission_method IN ('api', 'form', 'email', 'editorial', 'manual')", name="ck_opportunities_submission_method"),
        Index("ix_opportunities_domain_review_score", "domain_id", "review_status", "quality_score"),
        Index("ix_opportunities_review_status", "review_status"),
        Index("ix_opportunities_discovered_at", "discovered_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    domain_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("domains.id", ondelete="RESTRICT"), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    page_title: Mapped[str | None] = mapped_column(Text)
    page_description: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    opportunity_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'other'"))
    discovery_source: Mapped[str] = mapped_column(Text, nullable=False)
    discovery_query: Mapped[str | None] = mapped_column(Text)
    source_evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    page_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'new'"))
    review_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    hard_block_reason: Mapped[str | None] = mapped_column(Text)
    quality_score: Mapped[int | None] = mapped_column(Integer)
    score_breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    risk_flags: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    free_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    exchange_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    automation_policy: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    submission_method: Mapped[str | None] = mapped_column(Text)
    # 人工政策核验记录：按字段保存 value / verified_by / verified_at / evidence_url / evidence_note。
    # 与 score_breakdown.policy_assessment 中的机器推断状态分离，ready 门禁只认这里的人工核验。
    policy_verification: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'success', 'failed')", name="ck_discovery_runs_status"),
        Index("ix_discovery_runs_status_started", "status", "started_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    query: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    found_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    run_metadata: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class DiscoveryRunItem(Base):
    __tablename__ = "discovery_run_items"
    __table_args__ = (
        UniqueConstraint("run_id", "normalized_url", name="uq_discovery_run_items_run_url"),
        Index("ix_discovery_run_items_run_id", "run_id"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("discovery_runs.id", ondelete="CASCADE"), nullable=False)
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="SET NULL"))
    raw_url: Mapped[str | None] = mapped_column(Text)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int | None] = mapped_column(Integer)
    is_new: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    raw_item: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Keyword(TimestampMixin, Base):
    __tablename__ = "keywords"
    __table_args__ = (
        CheckConstraint("run_frequency IN ('daily', 'weekly', 'manual')", name="ck_keywords_run_frequency"),
        Index("ix_keywords_keyword", "keyword"),
        Index("uq_keywords_keyword_language_country", text("lower(keyword)"), "language", "country_code", unique=True),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ja'"))
    country_code: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'JP'"))
    category: Mapped[str | None] = mapped_column(Text)
    run_frequency: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'daily'"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    notes: Mapped[str | None] = mapped_column(Text)


class PageSnapshot(Base):
    __tablename__ = "page_snapshots"
    __table_args__ = (Index("ix_page_snapshots_opportunity_fetched", "opportunity_id", "fetched_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    opportunity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="CASCADE"), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    final_url: Mapped[str | None] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    fetch_status: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    extracted: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AiEvaluation(Base):
    __tablename__ = "ai_evaluations"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'success', 'failed', 'skipped')", name="ck_ai_evaluations_status"),
        Index("ix_ai_evaluations_opportunity_id", "opportunity_id"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    opportunity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    input_hash: Mapped[str | None] = mapped_column(Text)
    request: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    response: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    suggestions: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Submission(TimestampMixin, Base):
    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint("submission_status IN ('draft', 'ready', 'submitted', 'pending', 'accepted', 'rejected', 'withdrawn', 'closed')", name="ck_submissions_status"),
        CheckConstraint("submission_method IN ('api', 'form_manual', 'email_manual', 'editorial_manual')", name="ck_submissions_method"),
        CheckConstraint("language IN ('ja', 'en')", name="ck_submissions_language"),
        CheckConstraint("response_status IN ('none', 'replied', 'accepted', 'rejected', 'needs_info')", name="ck_submissions_response_status"),
        CheckConstraint(
            "submission_status <> 'submitted' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL "
            "AND submitted_by IS NOT NULL AND submitted_at IS NOT NULL AND ("
            "(jsonb_typeof(evidence_urls) = 'array' AND jsonb_array_length(evidence_urls) > 0) "
            "OR (execution_note IS NOT NULL AND length(btrim(execution_note)) > 0)))",
            name="ck_submissions_submitted_requires_approval_evidence",
        ),
        Index("ix_submissions_opportunity_id", "opportunity_id"),
        Index("ix_submissions_status", "submission_status"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    opportunity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="RESTRICT"), nullable=False)
    submission_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    submission_method: Mapped[str] = mapped_column(Text, nullable=False)
    target_submission_url: Mapped[str | None] = mapped_column(Text)
    contact_name: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    message_body: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'none'"))
    response_note: Mapped[str | None] = mapped_column(Text)
    evidence_urls: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    execution_note: Mapped[str | None] = mapped_column(Text)
    template_version: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str | None] = mapped_column(Text)
    form_fields: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class Backlink(TimestampMixin, Base):
    __tablename__ = "backlinks"
    __table_args__ = (
        CheckConstraint("link_status IN ('active', 'missing', 'redirected', 'inaccessible', 'uncertain')", name="ck_backlinks_link_status"),
        CheckConstraint("indexability IN ('indexable', 'noindex', 'blocked', 'unknown')", name="ck_backlinks_indexability"),
        Index("ix_backlinks_opportunity_status", "opportunity_id", "link_status"),
        Index("ix_backlinks_referring_page_url", "referring_page_url"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    opportunity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="RESTRICT"), nullable=False)
    submission_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="SET NULL"))
    referring_page_url: Mapped[str] = mapped_column(Text, nullable=False)
    target_url: Mapped[str] = mapped_column(Text, nullable=False)
    anchor_text: Mapped[str | None] = mapped_column(Text)
    rel_values: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    link_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'uncertain'"))
    indexability: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'unknown'"))
    first_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_http_status: Mapped[int | None] = mapped_column(Integer)
    canonical_url: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


class LinkCheck(Base):
    __tablename__ = "link_checks"
    __table_args__ = (
        CheckConstraint("fetch_status IN ('success', 'timeout', 'blocked', 'error')", name="ck_link_checks_fetch_status"),
        Index("ix_link_checks_backlink_checked", "backlink_id", "checked_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    backlink_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("backlinks.id", ondelete="CASCADE"), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    fetch_status: Mapped[str] = mapped_column(Text, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    final_url: Mapped[str | None] = mapped_column(Text)
    link_found: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    actual_href: Mapped[str | None] = mapped_column(Text)
    anchor_text: Mapped[str | None] = mapped_column(Text)
    rel_values: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    page_noindex: Mapped[bool | None] = mapped_column(Boolean)
    robots_allowed: Mapped[bool | None] = mapped_column(Boolean)
    response_hash: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)


class BlacklistDomain(Base):
    __tablename__ = "blacklist_domains"
    __table_args__ = (
        CheckConstraint(
            "reason_code IN ('PAID_LINK_REQUIRED', 'LINK_EXCHANGE_REQUIRED', 'SPAM_CONTENT', 'MALWARE_OR_SCAM', 'LINK_SELLING', 'AUTOMATION_PROHIBITED', 'IRRELEVANT_LOW_VALUE', 'MANUAL_BLOCK')",
            name="ck_blacklist_domains_reason",
        ),
        Index("ix_blacklist_domains_expires_at", "expires_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    domain: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    reason_code: Mapped[str] = mapped_column(Text, nullable=False)
    reason_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WhitelistDomain(Base):
    __tablename__ = "whitelist_domains"
    __table_args__ = (Index("ix_whitelist_domains_expires_at", "expires_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    domain: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    reason_code: Mapped[str | None] = mapped_column(Text)
    reason_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created_at", "created_at"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_actor_id", "actor_id"),
        Index("ix_audit_logs_action", "action"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    actor_label: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str | None] = mapped_column(Text)
    entity_id: Mapped[str | None] = mapped_column(Text)
    before_data: Mapped[dict | None] = mapped_column(JSONB)
    after_data: Mapped[dict | None] = mapped_column(JSONB)
    ip_address: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')", name="ck_jobs_status"),
        Index("ix_jobs_status_scheduled_at", "status", "scheduled_at"),
        Index("ix_jobs_job_type", "job_type"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    job_type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("100"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)


class SubmissionRevision(Base):
    __tablename__ = "submission_revisions"
    __table_args__ = (
        UniqueConstraint("submission_id", "version", name="uq_submission_revisions_submission_version"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str | None] = mapped_column(Text)
    message_body: Mapped[str | None] = mapped_column(Text)
    edited_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    change_note: Mapped[str | None] = mapped_column(Text)


class ExternalApiUsage(Base):
    __tablename__ = "external_api_usage"
    __table_args__ = (Index("ix_external_api_usage_provider_occurred", "provider", "occurred_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    units: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, server_default=text("0"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    usage_metadata: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class NotificationLog(Base):
    __tablename__ = "notification_logs"
    __table_args__ = (Index("ix_notification_logs_created_at", "created_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str | None] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    payload_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class WorkflowExecution(TimestampMixin, Base):
    __tablename__ = "workflow_executions"
    __table_args__ = (
        CheckConstraint("workflow_id IN ('wf01', 'wf02', 'wf03', 'wf04', 'wf05', 'wf06')", name="ck_workflow_executions_workflow_id"),
        CheckConstraint("trigger IN ('scheduled', 'manual')", name="ck_workflow_executions_trigger"),
        CheckConstraint("status IN ('running', 'success', 'failed')", name="ck_workflow_executions_status"),
        Index("ix_workflow_executions_workflow_started", "workflow_id", "started_at"),
        Index("ix_workflow_executions_status_started", "status", "started_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workflow_id: Mapped[str] = mapped_column(Text, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'scheduled'"))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'running'"))
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
