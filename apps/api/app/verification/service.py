"""Sprint 5: external backlink verification and append-only link check history."""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import AppError
from app.fetching.extract import ExtractedPage, LinkInfo, extract_html
from app.fetching.fetcher import PageFetchOutcome, fetch_page
from app.models import Backlink, LinkCheck, NotificationLog

CLEAR_HTTP_STATUSES = {404, 410}
CANONICAL_MISMATCH_RISK_FLAG = "canonical_mismatch"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class VerificationOutcome:
    backlink_id: uuid.UUID
    check_id: uuid.UUID | None
    status: str = "success"
    link_status: str | None = None
    indexability: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    notification_event: str | None = None
    risk_flags: list[str] = None  # type: ignore[assignment]
    notification_events: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.risk_flags is None:
            self.risk_flags = []
        if self.notification_events is None:
            self.notification_events = []


def normalize_link_target(url: str) -> str:
    """Normalize an http(s) URL for target matching.

    Ignores scheme (http/https), leading www., default ports, trailing slash and
    fragment. Path case and business query parameters are preserved so unrelated
    URLs are never treated as the same target.
    """
    raw = (url or "").strip()
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return raw
    host = (parsed.hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    port = parsed.port
    if port and not ((parsed.scheme == "http" and port == 80) or (parsed.scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parsed.path or ""
    while len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    if path == "/":
        path = ""
    query = ""
    if parsed.query:
        pairs = sorted(parse_qsl(parsed.query, keep_blank_values=True))
        query = "&".join(f"{k}={v}" for k, v in pairs)
    return f"{host}{path}" + (f"?{query}" if query else "")


def is_canonical_mismatch(source_url: str, canonical_url: str | None) -> bool:
    """HTTP 最终 URL 与页面声明的 canonical 不同即标记风险。

    canonical 不同本身不决定外链有效或失效：它只是独立风险标记，需人工确认
    页面是否把权重指向了其他 URL（跨域 canonical、canonical 指向 404 等）。
    """
    if not canonical_url:
        return False
    source_norm = normalize_link_target(source_url)
    canonical_norm = normalize_link_target(canonical_url)
    return bool(canonical_norm) and canonical_norm != source_norm


def link_matches_target(href: str, target_url: str, *, variants: tuple[str, ...] = ()) -> bool:
    """Return True when href matches target_url or an explicitly approved variant."""
    normalized = normalize_link_target(href)
    if not normalized:
        return False
    allowed = {normalize_link_target(target_url)}
    allowed.update(normalize_link_target(v) for v in variants if v)
    allowed.discard("")
    return normalized in allowed


def find_target_link(page: ExtractedPage, target_url: str, *, variants: tuple[str, ...] = ()) -> LinkInfo | None:
    for link in page.links:
        if link_matches_target(link.href, target_url, variants=variants):
            return link
    return None


def page_has_noindex(page: ExtractedPage, headers: dict[str, str]) -> bool:
    meta = (page.meta_robots or "").lower()
    x_robots = ""
    for key, value in (headers or {}).items():
        if str(key).lower() == "x-robots-tag":
            x_robots = f"{x_robots},{str(value).lower()}"
    combined = f"{meta},{x_robots}"
    tokens = {token.strip() for token in combined.replace(" ", ",").split(",") if token.strip()}
    return "noindex" in tokens or "none" in tokens


def _clean_rel(rels: list[str] | tuple[str, ...] | None) -> list[str]:
    result: list[str] = []
    for raw in rels or []:
        token = str(raw or "").strip().lower()
        if token and token not in result:
            result.append(token)
    return sorted(result)


def _previous_consecutive_missing(db: Session, backlink: Backlink, limit: int = 20) -> int:
    rows = db.scalars(
        select(LinkCheck)
        .where(LinkCheck.backlink_id == backlink.id)
        .order_by(LinkCheck.checked_at.desc(), LinkCheck.id.desc())
        .limit(limit)
    ).all()
    ref_norm = normalize_link_target(backlink.referring_page_url)
    count = 0
    for row in rows:
        final_norm = normalize_link_target(row.final_url or backlink.referring_page_url)
        accessible_absent = row.fetch_status == "success" and not row.link_found and final_norm == ref_norm
        if not accessible_absent:
            break
        count += 1
    return count


def _short_error(value: str | None) -> str | None:
    if not value:
        return None
    return value[:1000]


def _record_notification(
    db: Session,
    *,
    event_type: str,
    backlink: Backlink,
    check: LinkCheck,
    previous_status: str,
    new_status: str,
    message: str,
    extra: dict | None = None,
) -> None:
    payload = {
        "backlink_id": str(backlink.id),
        "opportunity_id": str(backlink.opportunity_id),
        "referring_page_url": backlink.referring_page_url,
        "target_url": backlink.target_url,
        "previous_status": previous_status,
        "link_status": new_status,
        "http_status": check.http_status,
        "error_message": check.error_message,
        "message": message,
    }
    if extra:
        payload.update(extra)
    db.add(
        NotificationLog(
            channel="in_app",
            target=None,
            event_type=event_type,
            payload_summary=payload,
            status="recorded",
        )
    )


async def verify_backlink(
    db: Session,
    settings: Settings,
    backlink_id: uuid.UUID,
    *,
    client: httpx.AsyncClient | None = None,
    resolver=None,
    now: datetime | None = None,
) -> VerificationOutcome:
    current = now or utcnow()
    backlink = db.get(Backlink, backlink_id)
    if backlink is None:
        raise AppError(404, "BACKLINK_NOT_FOUND", "外链记录不存在")

    owned_client = client is None
    active_client = client
    try:
        if active_client is None:
            active_client = httpx.AsyncClient(
                timeout=httpx.Timeout(settings.fetch_read_timeout_seconds, connect=settings.fetch_connect_timeout_seconds),
                trust_env=False,
            )
        outcome = await fetch_page(
            db,
            settings,
            backlink.referring_page_url,
            client=active_client,
            resolver=resolver,
            now=current,
        )
    finally:
        if owned_client and active_client is not None:
            await active_client.aclose()

    previous_status = backlink.link_status
    previous_rels = _clean_rel(backlink.rel_values or [])
    previous_canonical = backlink.canonical_url
    missing_threshold = max(1, settings.link_missing_alert_threshold)

    page: ExtractedPage | None = None
    matched: LinkInfo | None = None
    page_noindex: bool | None = None
    robots_allowed: bool | None = None
    response_hash: str | None = None
    link_status = "uncertain"
    indexability = "unknown"
    fetch_status = "error"
    http_status = outcome.status_code
    final_url = outcome.final_url or backlink.referring_page_url
    error_message: str | None = None
    actual_href: str | None = None
    anchor_text: str | None = None
    rel_values: list[str] = []
    link_found = False
    canonical_mismatch = False
    risk_flags: list[str] = []

    if outcome.kind == "ok" and outcome.response is not None:
        response = outcome.response
        fetch_status = "success"
        http_status = response.status_code or outcome.status_code
        final_url = outcome.final_url or response.url or backlink.referring_page_url
        robots_allowed = True
        response_hash = hashlib.sha256(response.content).hexdigest()
        page = extract_html(response.text, final_url)
        page_noindex = page_has_noindex(page, response.headers)
        indexability = "noindex" if page_noindex else "indexable"
        matched = find_target_link(page, backlink.target_url)
        if matched is not None:
            link_found = True
            actual_href = matched.href
            anchor_text = (matched.text or "")[:500] or None
            rel_values = _clean_rel(matched.rels)
            backlink.rel_values = rel_values
            if anchor_text is not None:
                backlink.anchor_text = anchor_text
        backlink.canonical_url = page.canonical_url
        canonical_mismatch = is_canonical_mismatch(final_url, page.canonical_url)
        if canonical_mismatch:
            risk_flags.append(CANONICAL_MISMATCH_RISK_FLAG)
        redirected = normalize_link_target(final_url) != normalize_link_target(backlink.referring_page_url)
        if redirected:
            link_status = "redirected"
            error_message = f"页面跳转到 {final_url}"
        elif link_found:
            link_status = "active"
        else:
            streak = _previous_consecutive_missing(db, backlink) + 1
            if streak >= missing_threshold:
                link_status = "missing"
                error_message = f"连续 {streak} 次检查未找到目标链接"
            else:
                link_status = "uncertain"
                error_message = f"未找到目标链接（连续 {streak}/{missing_threshold} 次，待复核）"
    else:
        kind = outcome.kind
        raw_code = outcome.error_code or "FETCH_FAILED"
        message = outcome.message or raw_code
        if kind == "robots":
            fetch_status = "blocked"
            robots_allowed = False
            indexability = "blocked"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        elif kind in {"blocked", "captcha"}:
            fetch_status = "blocked"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        elif kind == "rate_limited":
            fetch_status = "blocked"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        elif kind == "timeout":
            fetch_status = "timeout"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        elif kind in {"unsafe", "invalid_url"}:
            fetch_status = "error"
            indexability = "blocked"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        elif kind == "http_error":
            status_code = outcome.status_code
            fetch_status = "blocked" if status_code in {401, 403, 429} else "error"
            if status_code in CLEAR_HTTP_STATUSES:
                link_status = "inaccessible"
                error_message = f"HTTP {status_code}: 页面不可访问"
            elif status_code in {401, 403, 429}:
                link_status = "uncertain"
                error_message = f"{raw_code}: 访问受限或限流，暂不判定丢失"
            else:
                link_status = "uncertain"
                error_message = f"{raw_code}: {message}"
        elif kind == "non_html":
            fetch_status = "error"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"
        else:
            fetch_status = "error"
            link_status = "uncertain"
            error_message = f"{raw_code}: {message}"

    check = LinkCheck(
        backlink_id=backlink.id,
        checked_at=current,
        fetch_status=fetch_status,
        http_status=http_status,
        final_url=final_url,
        link_found=link_found,
        actual_href=actual_href,
        anchor_text=anchor_text,
        rel_values=rel_values,
        page_noindex=page_noindex,
        robots_allowed=robots_allowed,
        response_hash=response_hash,
        error_message=_short_error(error_message),
    )
    db.add(check)

    backlink.link_status = link_status
    backlink.indexability = indexability
    backlink.last_checked_at = current
    if http_status is not None:
        backlink.last_http_status = http_status
    if link_status == "active" and backlink.first_verified_at is None:
        backlink.first_verified_at = current

    notification_event: str | None = None
    notification_events: list[str] = []
    if link_status == "missing" and previous_status != "missing":
        notification_event = "link_missing"
        notification_events.append(notification_event)
        _record_notification(
            db,
            event_type=notification_event,
            backlink=backlink,
            check=check,
            previous_status=previous_status,
            new_status=link_status,
            message=f"外链连续 {missing_threshold} 次未找到：{backlink.referring_page_url}",
        )
    elif link_status == "redirected" and previous_status != "redirected":
        notification_event = "link_redirected"
        notification_events.append(notification_event)
        _record_notification(
            db,
            event_type=notification_event,
            backlink=backlink,
            check=check,
            previous_status=previous_status,
            new_status=link_status,
            message=f"外链来源页面发生跳转，需人工确认最终页：{backlink.referring_page_url}",
        )
    elif link_status == "inaccessible" and previous_status != "inaccessible":
        notification_event = "link_inaccessible"
        notification_events.append(notification_event)
        _record_notification(
            db,
            event_type=notification_event,
            backlink=backlink,
            check=check,
            previous_status=previous_status,
            new_status=link_status,
            message=f"外链来源页面不可访问：{backlink.referring_page_url}",
        )
    elif link_status == "active" and previous_status == "active" and rel_values != previous_rels:
        notification_event = "link_attributes_changed"
        notification_events.append(notification_event)
        _record_notification(
            db,
            event_type=notification_event,
            backlink=backlink,
            check=check,
            previous_status=previous_status,
            new_status=link_status,
            message=f"外链属性变化 rel：{previous_rels} -> {rel_values}",
        )

    if fetch_status == "success" and canonical_mismatch and normalize_link_target(previous_canonical or "") != normalize_link_target(backlink.canonical_url or ""):
        canonical_event = "link_canonical_mismatch"
        _record_notification(
            db,
            event_type=canonical_event,
            backlink=backlink,
            check=check,
            previous_status=previous_status,
            new_status=link_status,
            message=f"页面 canonical 与最终 URL 不一致，需人工确认：{backlink.canonical_url}",
            extra={
                "canonical_url": backlink.canonical_url,
                "previous_canonical_url": previous_canonical,
                "risk_flags": list(risk_flags),
            },
        )
        if notification_event is None:
            notification_event = canonical_event
        notification_events.append(canonical_event)

    db.commit()
    db.refresh(check)
    return VerificationOutcome(
        backlink_id=backlink.id,
        check_id=check.id,
        status="success",
        link_status=link_status,
        indexability=indexability,
        error_code=None,
        error_message=None,
        retryable=False,
        notification_event=notification_event,
        risk_flags=risk_flags,
        notification_events=notification_events,
    )
