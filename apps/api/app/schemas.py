from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Role = Literal["admin", "operator", "viewer"]


def _normalize_email(value: str) -> str:
    return value.strip().lower()


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)

    _norm = field_validator("email", mode="after")(_normalize_email)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    role: str
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None = None
    locked_until: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SessionInfo(BaseModel):
    expires_at: datetime
    idle_timeout_minutes: int


class MeResponse(BaseModel):
    user: UserOut
    csrf_token: str | None
    session: SessionInfo


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserCreateRequest(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=100)
    role: Role = "operator"
    password: str | None = Field(default=None, max_length=256)
    must_change_password: bool = True

    _norm = field_validator("email", mode="after")(_normalize_email)

    @field_validator("display_name")
    @classmethod
    def _strip_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("显示名称不能为空")
        return cleaned


class UserUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, max_length=256)
    must_change_password: bool | None = None

    @field_validator("display_name")
    @classmethod
    def _strip_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("显示名称不能为空")
        return cleaned


class UserCreateResponse(BaseModel):
    user: UserOut
    temporary_password: str | None = None


class UserListResponse(BaseModel):
    items: list[UserOut]
    page: int
    page_size: int
    total: int


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None = None
    actor_label: str | None = None
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    before_data: dict[str, Any] | None = None
    after_data: dict[str, Any] | None = None
    ip_address: str | None = None
    request_id: str | None = None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditLogOut]
    page: int
    page_size: int
    total: int


RunFrequency = Literal["daily", "weekly", "manual"]
DiscoveryProviderKind = Literal["seed", "csv", "rss", "search_api"]


def _clean_country(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().upper()
    if len(cleaned) != 2 or not cleaned.isalpha():
        raise ValueError("country_code 必须是 2 位字母国家代码（如 JP / US）")
    return cleaned


class KeywordCreateRequest(BaseModel):
    keyword: str = Field(min_length=1, max_length=200)
    language: str = Field(default="ja", min_length=2, max_length=16)
    country_code: str = Field(default="JP", min_length=2, max_length=2)
    category: str | None = Field(default=None, max_length=80)
    run_frequency: RunFrequency = "daily"
    priority: int = Field(default=0, ge=0, le=1000)
    enabled: bool = True
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("keyword")
    @classmethod
    def _strip_keyword(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("关键词不能为空")
        return cleaned

    @field_validator("language")
    @classmethod
    def _strip_language(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if len(cleaned) < 2:
            raise ValueError("language 不能为空")
        return cleaned

    _country = field_validator("country_code", mode="after")(_clean_country)

    @field_validator("category", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class KeywordUpdateRequest(BaseModel):
    keyword: str | None = Field(default=None, min_length=1, max_length=200)
    language: str | None = Field(default=None, min_length=2, max_length=16)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    category: str | None = Field(default=None, max_length=80)
    run_frequency: RunFrequency | None = None
    priority: int | None = Field(default=None, ge=0, le=1000)
    enabled: bool | None = None
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("keyword")
    @classmethod
    def _strip_keyword(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("关键词不能为空")
        return cleaned

    @field_validator("language")
    @classmethod
    def _strip_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip().lower()

    @field_validator("country_code")
    @classmethod
    def _country(cls, value: str | None) -> str | None:
        return _clean_country(value)

    @field_validator("category", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class KeywordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    keyword: str
    language: str
    country_code: str
    category: str | None = None
    run_frequency: str
    priority: int
    enabled: bool
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class KeywordListResponse(BaseModel):
    items: list[KeywordOut]
    page: int
    page_size: int
    total: int


class DiscoveryRunCreateRequest(BaseModel):
    provider: DiscoveryProviderKind
    query: str | None = Field(default=None, max_length=200)
    keyword_id: uuid.UUID | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    seed_urls: list[str] | None = Field(default=None, max_length=200)
    csv_content: str | None = Field(default=None, max_length=2000000)
    feed_urls: list[str] | None = Field(default=None, max_length=50)
    max_items: int | None = Field(default=None, ge=1, le=2000)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("language")
    @classmethod
    def _strip_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip().lower()

    @field_validator("country_code")
    @classmethod
    def _country(cls, value: str | None) -> str | None:
        return _clean_country(value)

    @field_validator("seed_urls", "feed_urls")
    @classmethod
    def _clean_url_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            return None
        for item in cleaned:
            if len(item) > 2048:
                raise ValueError("URL 过长（最大 2048 字符）")
        return cleaned


class DiscoveryRunOut(BaseModel):
    id: uuid.UUID
    provider: str
    provider_detail: str
    query: str | None = None
    language: str | None = None
    country_code: str | None = None
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    found_count: int
    new_count: int
    duplicate_count: int
    error_message: str | None = None
    keyword_id: str | None = None
    truncated_count: int = 0
    invalid_count: int = 0
    feeds: list[dict[str, Any]] | None = None
    warnings: list[str] | None = None


class DiscoveryRunListResponse(BaseModel):
    items: list[DiscoveryRunOut]
    page: int
    page_size: int
    total: int


class DomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    domain: str
    registrable_domain: str | None = None
    country_code: str | None = None
    primary_language: str | None = None
    domain_status: str
    first_seen_at: datetime
    last_seen_at: datetime


class OpportunityOut(BaseModel):
    id: uuid.UUID
    domain_id: uuid.UUID
    domain: str
    source_url: str
    normalized_url: str
    page_title: str | None = None
    page_description: str | None = None
    language: str | None = None
    category: str | None = None
    opportunity_type: str
    discovery_source: str
    discovery_query: str | None = None
    source_evidence: dict[str, Any]
    page_status: str
    review_status: str
    hard_block_reason: str | None = None
    quality_score: int | None = None
    score_breakdown: dict[str, Any]
    risk_flags: list[Any]
    free_status: str
    exchange_status: str
    automation_policy: str
    submission_method: str | None = None
    reviewer_id: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    discovered_at: datetime
    created_at: datetime
    updated_at: datetime


class OpportunityDiscoveryItem(BaseModel):
    run_id: uuid.UUID
    provider: str
    query: str | None = None
    started_at: datetime
    position: int | None = None
    normalized_url: str
    is_new: bool
    raw_url: str | None = None


class PageSnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str
    final_url: str | None = None
    http_status: int | None = None
    fetch_status: str
    content_hash: str | None = None
    title: str | None = None
    description: str | None = None
    language: str | None = None
    fetched_at: datetime


class AiEvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_hash: str | None = None
    status: str
    confidence: float | None = None
    request: dict[str, Any] = Field(default_factory=dict)
    response: dict[str, Any] = Field(default_factory=dict)
    suggestions: dict[str, Any] = Field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    created_at: datetime


class OpportunityDetailOut(OpportunityOut):
    domain_detail: DomainOut
    discoveries: list[OpportunityDiscoveryItem]
    evaluations: list[AiEvaluationOut] = Field(default_factory=list)
    snapshots: list[PageSnapshotOut] = Field(default_factory=list)


class OpportunityListResponse(BaseModel):
    items: list[OpportunityOut]
    page: int
    page_size: int
    total: int


class OpportunityEvaluateRequest(BaseModel):
    force_fetch: bool = False


class OpportunityEvaluateQueuedResponse(BaseModel):
    opportunity_id: uuid.UUID
    job_id: uuid.UUID
    status: str = "queued"


class InternalEvaluateResponse(BaseModel):
    opportunity_id: uuid.UUID
    status: str
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    page_status: str | None = None
    review_status: str | None = None
    quality_score: int | None = None
    hard_block_reason: str | None = None
    ai_status: str | None = None


BLACKLIST_REASONS = (
    "PAID_LINK_REQUIRED",
    "LINK_EXCHANGE_REQUIRED",
    "SPAM_CONTENT",
    "MALWARE_OR_SCAM",
    "LINK_SELLING",
    "AUTOMATION_PROHIBITED",
    "IRRELEVANT_LOW_VALUE",
    "MANUAL_BLOCK",
)


def _clean_domain_name(value: str) -> str:
    import re

    cleaned = value.strip().lower().rstrip(".")
    if cleaned.startswith("www."):
        cleaned = cleaned[4:]
    if not re.fullmatch(r"(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}", cleaned):
        raise ValueError("domain 必须是合法域名（如 example.com），不能包含协议、路径或端口")
    return cleaned


class BlacklistDomainCreateRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    reason_code: Literal[
        "PAID_LINK_REQUIRED",
        "LINK_EXCHANGE_REQUIRED",
        "SPAM_CONTENT",
        "MALWARE_OR_SCAM",
        "LINK_SELLING",
        "AUTOMATION_PROHIBITED",
        "IRRELEVANT_LOW_VALUE",
        "MANUAL_BLOCK",
    ] = "MANUAL_BLOCK"
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        return _clean_domain_name(value)


class BlacklistDomainUpdateRequest(BaseModel):
    reason_code: Literal[
        "PAID_LINK_REQUIRED",
        "LINK_EXCHANGE_REQUIRED",
        "SPAM_CONTENT",
        "MALWARE_OR_SCAM",
        "LINK_SELLING",
        "AUTOMATION_PROHIBITED",
        "IRRELEVANT_LOW_VALUE",
        "MANUAL_BLOCK",
    ] | None = None
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None


class BlacklistDomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    domain: str
    reason_code: str
    reason_note: str | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime
    expires_at: datetime | None = None


class BlacklistDomainListResponse(BaseModel):
    items: list[BlacklistDomainOut]
    page: int
    page_size: int
    total: int


class WhitelistDomainCreateRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=253)
    reason_code: str | None = Field(default=None, max_length=80)
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        return _clean_domain_name(value)


class WhitelistDomainUpdateRequest(BaseModel):
    reason_code: str | None = Field(default=None, max_length=80)
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None


class WhitelistDomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    domain: str
    reason_code: str | None = None
    reason_note: str | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime
    expires_at: datetime | None = None


class WhitelistDomainListResponse(BaseModel):
    items: list[WhitelistDomainOut]
    page: int
    page_size: int
    total: int


class InternalExecuteResponse(BaseModel):
    run_id: uuid.UUID
    status: str
    found_count: int
    new_count: int
    duplicate_count: int
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False


def _clean_http_url(value: str | None) -> str | None:
    from urllib.parse import urlsplit

    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 2048:
        raise ValueError("URL 过长（最大 2048 字符）")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL 必须是 http(s) 地址")
    return cleaned


class OpportunityReviewNoteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class OpportunityVerifyRequest(BaseModel):
    free_status: Literal["free", "unknown"] | None = None
    exchange_status: Literal["no_exchange", "unknown"] | None = None
    automation_policy: Literal["allowed", "unknown", "manual_only"] | None = None
    submission_method: Literal["form", "email", "editorial", "manual"] | None = None
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("核验说明不能为空")
        return cleaned


class OpportunityBlockDomainRequest(BaseModel):
    reason_code: Literal[
        "PAID_LINK_REQUIRED",
        "LINK_EXCHANGE_REQUIRED",
        "SPAM_CONTENT",
        "MALWARE_OR_SCAM",
        "LINK_SELLING",
        "AUTOMATION_PROHIBITED",
        "IRRELEVANT_LOW_VALUE",
        "MANUAL_BLOCK",
    ] = "MANUAL_BLOCK"
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None
    note: str | None = Field(default=None, max_length=2000)


class OpportunityWhitelistDomainRequest(BaseModel):
    reason_code: str | None = Field(default=None, max_length=80)
    reason_note: str | None = Field(default=None, max_length=1000)
    expires_at: datetime | None = None


SubmissionStatus = Literal["draft", "ready", "submitted", "pending", "accepted", "rejected", "withdrawn", "closed"]
SubmissionMethod = Literal["api", "form_manual", "email_manual", "editorial_manual"]
SubmissionLanguage = Literal["ja", "en"]
SubmissionResponseStatus = Literal["none", "replied", "accepted", "rejected", "needs_info"]


class SubmissionCreateRequest(BaseModel):
    opportunity_id: uuid.UUID
    language: SubmissionLanguage | None = None
    submission_method: SubmissionMethod | None = None
    target_submission_url: str | None = Field(default=None, max_length=2048)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=320)
    follow_up_at: datetime | None = None

    @field_validator("target_submission_url")
    @classmethod
    def _target_url(cls, value: str | None) -> str | None:
        return _clean_http_url(value)

    @field_validator("contact_email")
    @classmethod
    def _contact_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if "@" not in cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("联系邮箱格式不正确")
        return cleaned

    @field_validator("contact_name")
    @classmethod
    def _contact_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class SubmissionUpdateRequest(BaseModel):
    subject: str | None = Field(default=None, max_length=500)
    message_body: str | None = Field(default=None, max_length=20000)
    submission_method: SubmissionMethod | None = None
    target_submission_url: str | None = Field(default=None, max_length=2048)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=320)
    follow_up_at: datetime | None = None
    change_note: str | None = Field(default=None, max_length=500)

    @field_validator("subject", "message_body")
    @classmethod
    def _non_empty_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("内容不能为空")
        return cleaned

    @field_validator("target_submission_url")
    @classmethod
    def _target_url(cls, value: str | None) -> str | None:
        return _clean_http_url(value)

    @field_validator("contact_email")
    @classmethod
    def _contact_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if "@" not in cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("联系邮箱格式不正确")
        return cleaned

    @field_validator("contact_name")
    @classmethod
    def _contact_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class SubmissionReadyRequest(BaseModel):
    content_reviewed: bool = False
    target_entry_verified: bool = False
    rules_confirmed: bool = False
    note: str | None = Field(default=None, max_length=2000)


class SubmissionApproveRequest(BaseModel):
    confirm_rules: bool = False
    note: str | None = Field(default=None, max_length=2000)


class SubmissionMarkSubmittedRequest(BaseModel):
    operator_confirmed: bool = False
    submitted_at: datetime | None = None
    evidence_urls: list[str] = Field(default_factory=list, max_length=20)
    execution_note: str | None = Field(default=None, max_length=5000)

    @field_validator("evidence_urls")
    @classmethod
    def _evidence_urls(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            url = _clean_http_url(item)
            if not url:
                raise ValueError("提交证据 URL 不能为空")
            cleaned.append(url)
        return cleaned

    @field_validator("execution_note")
    @classmethod
    def _execution_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class SubmissionRecordResponseRequest(BaseModel):
    response_status: Literal["replied", "accepted", "rejected", "needs_info"]
    response_note: str = Field(min_length=1, max_length=4000)
    follow_up_at: datetime | None = None

    @field_validator("response_note")
    @classmethod
    def _response_note(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("反馈说明不能为空")
        return cleaned


class SubmissionOut(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    domain: str | None = None
    opportunity_url: str | None = None
    opportunity_title: str | None = None
    submission_status: str
    submission_method: str
    target_submission_url: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    subject: str | None = None
    message_body: str | None = None
    language: str
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    submitted_by: uuid.UUID | None = None
    submitted_at: datetime | None = None
    follow_up_at: datetime | None = None
    response_status: str
    response_note: str | None = None
    evidence_urls: list[Any] = Field(default_factory=list)
    execution_note: str | None = None
    template_version: str | None = None
    model_version: str | None = None
    form_fields: list[Any] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SubmissionRevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    subject: str | None = None
    message_body: str | None = None
    edited_by: uuid.UUID | None = None
    created_at: datetime
    change_note: str | None = None


class SubmissionDetailOut(SubmissionOut):
    opportunity: OpportunityOut
    revisions: list[SubmissionRevisionOut] = Field(default_factory=list)


class SubmissionListResponse(BaseModel):
    items: list[SubmissionOut]
    page: int
    page_size: int
    total: int


class SubmissionTemplateOut(BaseModel):
    language: str
    version: str
    model_version: str
    site: dict[str, Any]
    introduction: str
    subject: str
    message_template: str
    form_fields: list[dict[str, Any]]
    notes: list[str]


class SubmissionTemplateListResponse(BaseModel):
    items: list[SubmissionTemplateOut]
