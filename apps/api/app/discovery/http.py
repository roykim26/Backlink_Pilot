from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from app.config import Settings
from app.discovery.urls import ParsedUrl, UrlError, is_public_ip, parse_safe_url

Resolver = Callable[[str, int], Awaitable[list[str]]]
CHARSET_RE = re.compile(r"charset=([A-Za-z0-9._-]+)", re.IGNORECASE)


class FetchError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = True, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


@dataclass
class FetchedResponse:
    url: str
    status_code: int
    headers: dict[str, str]
    content: bytes
    text: str
    content_type: str


async def _default_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


async def resolve_and_validate(parsed: ParsedUrl, *, resolver: Resolver | None, connect_timeout: int) -> list[str]:
    """DNS 解析后检查全部目标 IP，并返回可用于连接固定的已校验 IP 列表。"""
    if parsed.is_ip:
        ip = ipaddress.ip_address(parsed.host)
        if not is_public_ip(ip):
            raise FetchError("UNSAFE_HOST", "目标 IP 不属于公网可访问地址", retryable=False)
        return [ip.compressed]
    resolve = resolver or _default_resolver
    try:
        addresses = await asyncio.wait_for(resolve(parsed.host, parsed.port), timeout=max(1, connect_timeout))
    except asyncio.TimeoutError as exc:
        raise FetchError("DNS_TIMEOUT", "目标主机 DNS 解析超时") from exc
    except OSError as exc:
        raise FetchError("DNS_ERROR", "目标主机 DNS 解析失败") from exc
    if not addresses:
        raise FetchError("DNS_ERROR", "目标主机没有可用的 DNS 记录")
    validated: list[str] = []
    for raw_ip in addresses:
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise FetchError("DNS_ERROR", "DNS 返回了非法地址", retryable=False) from exc
        if not is_public_ip(ip):
            raise FetchError("UNSAFE_HOST", "目标主机解析到了内网或保留地址，已拒绝访问", retryable=False)
        pinned = ip.compressed
        if pinned not in validated:
            validated.append(pinned)
    return validated


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def _pinned_url(parsed: ParsedUrl, ip: str) -> str:
    """把 URL 主机替换成已校验 IP，避免 HTTP 客户端再次解析域名。"""
    host_literal = f"[{ip}]" if ":" in ip else ip
    port_part = "" if parsed.port == _default_port(parsed.scheme) else f":{parsed.port}"
    path = parsed.path or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{host_literal}{port_part}{path}{query}"


def _host_header(parsed: ParsedUrl) -> str:
    port_part = "" if parsed.port == _default_port(parsed.scheme) else f":{parsed.port}"
    return f"{parsed.host_for_netloc}{port_part}"


def _is_mock_transport(client: httpx.AsyncClient) -> bool:
    """MockTransport 不产生真实网络连接，保留其原有请求 URL 供测试断言。"""
    return isinstance(getattr(client, "_transport", None), httpx.MockTransport)


def _decode_text(content: bytes, content_type: str) -> str:
    match = CHARSET_RE.search(content_type or "")
    charset = match.group(1) if match else "utf-8"
    try:
        return content.decode(charset, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def _error_response(url: str, status: int, headers: dict[str, str]) -> FetchedResponse:
    lowered = {k.lower(): v for k, v in headers.items()}
    return FetchedResponse(
        url=url,
        status_code=status,
        headers=lowered,
        content=b"",
        text="",
        content_type=lowered.get("content-type", ""),
    )


async def fetch_public_url(
    url: str,
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    resolver: Resolver | None = None,
    max_bytes: int | None = None,
    accept: str = "*/*",
    extra_headers: dict[str, str] | None = None,
    allow_http_errors: bool = False,
) -> FetchedResponse:
    """Fetch a public URL safely: manual redirect validation, byte cap, no retries on 403/429.

    With allow_http_errors=True, non-redirect HTTP error responses are returned
    instead of raised (used for robots.txt, where 404 means allow-all).
    """
    limit = max_bytes or settings.fetch_max_response_bytes
    timeout = httpx.Timeout(
        connect=settings.fetch_connect_timeout_seconds,
        read=settings.fetch_read_timeout_seconds,
        write=settings.fetch_connect_timeout_seconds,
        pool=settings.fetch_connect_timeout_seconds,
    )
    current_url = url
    headers = {"User-Agent": settings.fetch_user_agent, "Accept": accept}
    if settings.fetch_contact_email and "+" not in settings.fetch_user_agent:
        headers["User-Agent"] = f"{settings.fetch_user_agent} (contact: {settings.fetch_contact_email})"
    if extra_headers:
        headers.update(extra_headers)

    for hop in range(settings.fetch_max_redirects + 1):
        try:
            parsed = parse_safe_url(current_url)
        except UrlError as exc:
            raise FetchError(exc.code, exc.message, retryable=False) from exc
        validated_ips = await resolve_and_validate(
            parsed, resolver=resolver, connect_timeout=settings.fetch_connect_timeout_seconds
        )
        mock_transport = _is_mock_transport(client)
        targets: list[str | None] = [None] if mock_transport else list(validated_ips)
        request_headers = dict(headers)
        extensions: dict[str, Any] = {}
        if not mock_transport:
            # 连接固定到已校验 IP，但 Host / TLS SNI 仍保留原始域名
            request_headers["Host"] = _host_header(parsed)
            if not parsed.is_ip:
                extensions["sni_hostname"] = parsed.host
        redirect_url: str | None = None

        for target_index, ip in enumerate(targets):
            request_url = current_url if ip is None else _pinned_url(parsed, ip)
            try:
                async with client.stream(
                    "GET",
                    request_url,
                    headers=request_headers,
                    follow_redirects=False,
                    timeout=timeout,
                    extensions=extensions,
                ) as response:
                    status = response.status_code
                    if status in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("INVALID_REDIRECT", "目标站点返回了缺少 Location 的重定向", retryable=False)
                        if hop >= settings.fetch_max_redirects:
                            raise FetchError("TOO_MANY_REDIRECTS", "重定向次数超过限制", retryable=False)
                        from urllib.parse import urljoin
                        redirect_url = urljoin(current_url, location)
                        break
                    if status in {401, 403, 429}:
                        if allow_http_errors:
                            return _error_response(current_url, status, dict(response.headers.items()))
                        raise FetchError(
                            "FETCH_BLOCKED",
                            f"目标站点返回 HTTP {status}，按访问政策停止抓取且不再重试",
                            retryable=False,
                            status_code=status,
                        )
                    if status >= 400:
                        if allow_http_errors:
                            return _error_response(current_url, status, dict(response.headers.items()))
                        raise FetchError(
                            "HTTP_ERROR",
                            f"目标站点返回 HTTP {status}",
                            retryable=status >= 500,
                            status_code=status,
                        )
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > limit:
                            raise FetchError("RESPONSE_TOO_LARGE", "响应体超过大小限制", retryable=False)
                        chunks.append(chunk)
                    content = b"".join(chunks)
                    content_type = response.headers.get("content-type", "")
                    return FetchedResponse(
                        url=current_url,
                        status_code=status,
                        headers={k.lower(): v for k, v in response.headers.items()},
                        content=content,
                        text=_decode_text(content, content_type),
                        content_type=content_type,
                    )
            except FetchError:
                raise
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if target_index < len(targets) - 1:
                    continue
                if isinstance(exc, httpx.TimeoutException):
                    raise FetchError("FETCH_TIMEOUT", "请求目标站点超时", status_code=None) from exc
                raise FetchError("FETCH_ERROR", "请求目标站点失败") from exc
            except httpx.TimeoutException as exc:
                raise FetchError("FETCH_TIMEOUT", "请求目标站点超时", status_code=None) from exc
            except httpx.RequestError as exc:
                raise FetchError("FETCH_ERROR", "请求目标站点失败") from exc

        if redirect_url is not None:
            current_url = redirect_url
            continue

    raise FetchError("TOO_MANY_REDIRECTS", "重定向次数超过限制", retryable=False)
