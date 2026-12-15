from __future__ import annotations

from dataclasses import dataclass, field

import httpx
from sqlalchemy.orm import Session

from app.config import Settings
from app.discovery.http import FetchedResponse, FetchError, Resolver, fetch_public_url
from app.discovery.urls import UrlError, parse_safe_url
from app.fetching.rate_limit import reserve_fetch_slot
from app.fetching.robots import RobotsResult, check_robots

CAPTCHA_MARKERS = (
    "cf_chl_opt",
    "cf-chl-",
    "challenge-platform",
    "g-recaptcha",
    "h-captcha",
    "hcaptcha.com",
    "recaptcha/api.js",
    "verify you are human",
    "checking your browser",
    "just a moment...",
    "attention required! | cloudflare",
    "アクセスが制限されています",
    "認証してください",
    "are you a robot",
)


@dataclass
class PageFetchOutcome:
    kind: str  # ok | invalid_url | unsafe | robots | rate_limited | blocked | http_error | non_html | captcha | timeout | error
    url: str
    error_code: str | None = None
    message: str | None = None
    retryable: bool = False
    status_code: int | None = None
    response: FetchedResponse | None = None
    final_url: str | None = None
    retry_after_seconds: int = 0
    extra: dict = field(default_factory=dict)


def detect_captcha(html_text: str) -> str | None:
    lowered = (html_text or "").lower()
    for marker in CAPTCHA_MARKERS:
        if marker in lowered:
            return marker
    return None


def _looks_like_html(response: FetchedResponse) -> bool:
    content_type = (response.content_type or "").lower()
    if "html" in content_type or "xml" in content_type:
        return True
    if content_type and "text/plain" not in content_type:
        return False
    head = (response.text or "")[:2048].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<body" in head


async def fetch_page(
    db: Session,
    settings: Settings,
    url: str,
    *,
    client: httpx.AsyncClient,
    resolver: Resolver | None = None,
    now=None,
    robots_cache: dict[str, RobotsResult] | None = None,
) -> PageFetchOutcome:
    """Polite fetch: safe URL → robots.txt → DB-backed rate limit → bounded HTTP fetch."""
    try:
        parsed = parse_safe_url(url)
    except UrlError as exc:
        unsafe = exc.code in {"UNSAFE_URL", "UNSAFE_HOST", "BLOCKED_HOST"}
        return PageFetchOutcome(
            kind="unsafe" if unsafe else "invalid_url",
            url=url,
            error_code=exc.code,
            message=exc.message,
            retryable=False,
        )
    robots = await check_robots(url, client=client, settings=settings, resolver=resolver, cache=robots_cache)
    if not robots.allowed:
        return PageFetchOutcome(
            kind="robots",
            url=url,
            error_code=robots.reason or "ROBOTS_DISALLOWED",
            message=robots.message or "robots.txt 拒绝抓取",
            retryable=robots.retryable,
            status_code=robots.status_code,
        )
    decision = reserve_fetch_slot(db, parsed.host, settings, now=now)
    if not decision.allowed:
        return PageFetchOutcome(
            kind="rate_limited",
            url=url,
            error_code=decision.code,
            message=decision.message,
            retryable=decision.retryable,
            retry_after_seconds=decision.retry_after_seconds,
        )
    try:
        response = await fetch_public_url(
            url,
            client=client,
            settings=settings,
            resolver=resolver,
            accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
            allow_http_errors=True,
        )
    except FetchError as exc:
        code = exc.code
        if exc.status_code in {401, 403, 429} or code == "FETCH_BLOCKED":
            kind = "blocked"
        elif code == "FETCH_TIMEOUT":
            kind = "timeout"
        elif code in {"UNSAFE_URL", "UNSAFE_HOST", "BLOCKED_HOST"}:
            kind = "unsafe"
        else:
            kind = "error"
        return PageFetchOutcome(
            kind=kind,
            url=url,
            error_code=code,
            message=exc.message,
            retryable=exc.retryable,
            status_code=exc.status_code,
        )
    status = response.status_code
    final_url = response.url
    if 300 <= status < 400:
        return PageFetchOutcome("http_error", url, "HTTP_REDIRECT_UNRESOLVED", f"HTTP {status}", retryable=False, status_code=status, response=response, final_url=final_url)
    if status >= 400:
        retryable = status >= 500 or status == 429
        return PageFetchOutcome(
            "http_error",
            url,
            f"HTTP_{status}",
            f"目标页面返回 HTTP {status}",
            retryable=retryable,
            status_code=status,
            response=response,
            final_url=final_url,
        )
    if not _looks_like_html(response):
        return PageFetchOutcome(
            "non_html",
            url,
            "NON_HTML_CONTENT",
            f"响应类型不是 HTML：{response.content_type or 'unknown'}",
            retryable=False,
            status_code=status,
            response=response,
            final_url=final_url,
        )
    captcha = detect_captcha(response.text)
    if captcha:
        return PageFetchOutcome(
            "captcha",
            url,
            "CAPTCHA_DETECTED",
            f"页面疑似验证码/人机验证（命中标记：{captcha}），已停止且不绕过",
            retryable=False,
            status_code=status,
            response=response,
            final_url=final_url,
        )
    return PageFetchOutcome("ok", url, status_code=status, response=response, final_url=final_url)