from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.config import Settings
from app.discovery.http import FetchError, Resolver, fetch_public_url
from app.discovery.urls import UrlError, parse_safe_url

ROBOTS_MAX_BYTES = 512 * 1024
ROBOTS_CACHE_TTL_SECONDS = 3600


@dataclass
class RobotsResult:
    allowed: bool
    reason: str | None = None
    message: str | None = None
    retryable: bool = False
    fetched: bool = False
    status_code: int | None = None


def _parse_robots(text: str, *, user_agent: str, url: str) -> bool:
    parser = RobotFileParser()
    parser.set_url(url)
    parser.parse((text or "").splitlines())
    try:
        return bool(parser.can_fetch(user_agent, url))
    except Exception:  # noqa: BLE001 - malformed robots.txt: fail closed
        return False


async def check_robots(
    url: str,
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    resolver: Resolver | None = None,
    cache: dict[str, RobotsResult] | None = None,
) -> RobotsResult:
    """Consult robots.txt for the page URL. Fail closed when robots.txt is unavailable."""
    if not settings.fetch_respect_robots:
        return RobotsResult(allowed=True)
    try:
        parsed = parse_safe_url(url)
    except UrlError as exc:
        return RobotsResult(False, exc.code, exc.message, retryable=False)
    default_port = 443 if parsed.scheme == "https" else 80
    port_part = f":{parsed.port}" if parsed.port != default_port else ""
    host_key = f"{parsed.scheme}://{parsed.host_for_netloc}{port_part}"
    if cache is not None and host_key in cache:
        return cache[host_key]
    robots_url = f"{host_key}/robots.txt"
    try:
        response = await fetch_public_url(
            robots_url,
            client=client,
            settings=settings,
            resolver=resolver,
            max_bytes=ROBOTS_MAX_BYTES,
            accept="text/plain,text/*;q=0.9,*/*;q=0.1",
            allow_http_errors=True,
        )
    except FetchError as exc:
        result = RobotsResult(
            False,
            f"ROBOTS_{exc.code}",
            f"robots.txt 获取失败（{exc.code}）：{exc.message}",
            retryable=exc.retryable,
            fetched=True,
        )
        if cache is not None:
            cache[host_key] = result
        return result

    status = response.status_code
    if status in {404, 410}:
        result = RobotsResult(True, None, "站点未提供 robots.txt", fetched=True, status_code=status)
    elif status == 429 or status == 401 or status == 403:
        result = RobotsResult(
            False,
            "ROBOTS_UNAVAILABLE",
            f"robots.txt 返回 HTTP {status}，按访问政策停止抓取",
            retryable=False,
            fetched=True,
            status_code=status,
        )
    elif status >= 500:
        result = RobotsResult(
            False,
            "ROBOTS_UNAVAILABLE",
            f"robots.txt 返回 HTTP {status}，无法确认访问政策，先停止抓取",
            retryable=True,
            fetched=True,
            status_code=status,
        )
    elif status >= 400:
        result = RobotsResult(
            False,
            "ROBOTS_UNAVAILABLE",
            f"robots.txt 返回 HTTP {status}，无法确认访问政策",
            retryable=False,
            fetched=True,
            status_code=status,
        )
    else:
        allowed = _parse_robots(response.text or "", user_agent=settings.fetch_user_agent, url=url)
        if allowed:
            result = RobotsResult(True, None, None, fetched=True, status_code=status)
        else:
            result = RobotsResult(
                False,
                "ROBOTS_DISALLOWED",
                "robots.txt 禁止抓取该路径，已停止抓取（不绕过）",
                retryable=False,
                fetched=True,
                status_code=status,
            )
    if cache is not None:
        cache[host_key] = result
    return result


def robots_host(url: str) -> str:
    """Return the host key used for robots/rate-limit bookkeeping."""
    return (urlsplit(url).hostname or "").lower()
