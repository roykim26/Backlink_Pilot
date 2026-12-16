from __future__ import annotations

from typing import Any

import httpx

from app.config import Settings
from app.discovery.http import Resolver
from app.discovery.providers.base import DiscoveryProvider, ProviderError
from app.discovery.types import Candidate, DiscoveryResult


def extract_search_items(payload: Any) -> list[dict]:
    """Accept common result envelopes so adapter parsing is defensive."""
    if not isinstance(payload, dict):
        return []
    candidates: Any = None
    for key in ("results", "items"):
        if isinstance(payload.get(key), list):
            candidates = payload[key]
            break
    if candidates is None and isinstance(payload.get("web"), dict):
        candidates = payload["web"].get("results")
    if candidates is None and isinstance(payload.get("data"), dict):
        candidates = payload["data"].get("results") or payload["data"].get("items")
    if candidates is None and isinstance(payload.get("data"), list):
        candidates = payload["data"]
    if not isinstance(candidates, list):
        return []
    return [item for item in candidates if isinstance(item, dict)]


def _pick(item: dict, names: tuple[str, ...]) -> str | None:
    for name in names:
        value = item.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


class SearchApiProvider(DiscoveryProvider):
    name = "search_api"

    def __init__(self, *, settings: Settings, client: httpx.AsyncClient, resolver: Resolver | None = None) -> None:
        self.settings = settings
        self.client = client
        self.resolver = resolver
        self.provider_detail = settings.search_provider if settings.search_provider in {"deepseek", "brave"} else "none"
        self.external_request_count = 0

    @property
    def billing_rule(self) -> str:
        if self.provider_detail == "deepseek":
            return "success_only"
        if self.provider_detail == "brave":
            return "per_request"
        return "unknown"

    @property
    def unit_cost_usd(self) -> float:
        if self.provider_detail == "deepseek":
            return float(self.settings.deepseek_search_cost_per_1000_usd) / 1000.0
        if self.provider_detail == "brave":
            return float(self.settings.brave_search_cost_per_1000_usd) / 1000.0
        return 0.0

    def _ensure_enabled(self) -> None:
        detail = self.provider_detail
        if detail == "deepseek" and self.settings.deepseek_search_enabled:
            if self.settings.deepseek_search_api_key or self.settings.deepseek_api_key:
                return
        if detail == "brave" and self.settings.brave_search_enabled and self.settings.brave_search_api_key:
            return
        raise ProviderError(
            "SEARCH_PROVIDER_DISABLED",
            "搜索 API 当前未启用：请先按 TECH_STACK_DECISIONS 配置预算、密钥并设置 SEARCH_PROVIDER",
            retryable=False,
        )

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        self._ensure_enabled()
        timeout = httpx.Timeout(
            connect=self.settings.fetch_connect_timeout_seconds,
            read=self.settings.fetch_read_timeout_seconds,
            write=self.settings.fetch_connect_timeout_seconds,
            pool=self.settings.fetch_connect_timeout_seconds,
        )
        if self.provider_detail == "deepseek":
            payload = await self._search_deepseek(query, language, country, timeout)
        else:
            payload = await self._search_brave(query, language, country, timeout)
        raw_items = extract_search_items(payload)
        count_limit = (
            self.settings.deepseek_search_count_per_query
            if self.provider_detail == "deepseek"
            else self.settings.brave_search_count_per_query
        )
        items: list[Candidate] = []
        for item in raw_items[:count_limit]:
            url = _pick(item, ("url", "link", "href"))
            if not url:
                continue
            items.append(
                Candidate(
                    raw_url=url,
                    title=_pick(item, ("title", "name")) or None,
                    description=_pick(item, ("description", "snippet", "content", "summary")) or None,
                    source_url=None,
                    metadata={"search_provider": self.provider_detail},
                )
            )
        for index, candidate in enumerate(items, start=1):
            candidate.position = index
        return DiscoveryResult(
            provider=self.name,
            provider_detail=self.provider_detail,
            query=query,
            items=items,
            metadata={
                "result_count": len(items),
                "unit_cost_usd": self.unit_cost_usd,
                "external_request_count": self.external_request_count,
                "billing_rule": self.billing_rule,
            },
        )

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict:
        self.external_request_count += 1
        try:
            if method == "GET":
                response = await self.client.get(url, follow_redirects=False, **kwargs)
            else:
                response = await self.client.post(url, follow_redirects=False, **kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderError("SEARCH_TIMEOUT", "搜索 API 请求超时") from exc
        except httpx.RequestError as exc:
            raise ProviderError("SEARCH_REQUEST_FAILED", "搜索 API 网络请求失败") from exc

        if response.status_code in {401, 403}:
            raise ProviderError("SEARCH_AUTH_FAILED", f"搜索 API 鉴权失败（HTTP {response.status_code}）", retryable=False)
        if response.status_code == 429:
            raise ProviderError("SEARCH_RATE_LIMITED", "搜索 API 返回限流（HTTP 429）", retryable=True)
        if response.status_code >= 500:
            raise ProviderError("SEARCH_UPSTREAM_ERROR", f"搜索 API 上游错误（HTTP {response.status_code}）", retryable=True)
        if response.status_code >= 400:
            raise ProviderError("SEARCH_REQUEST_REJECTED", f"搜索 API 拒绝请求（HTTP {response.status_code}）", retryable=False)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("SEARCH_BAD_RESPONSE", "搜索 API 返回了非 JSON 响应", retryable=False) from exc
        if not isinstance(payload, dict):
            raise ProviderError("SEARCH_BAD_RESPONSE", "搜索 API 返回结构不符合预期", retryable=False)
        return payload

    async def _search_brave(self, query: str, language: str, country: str | None, timeout: httpx.Timeout) -> dict:
        params = {
            "q": query,
            "count": self.settings.brave_search_count_per_query,
            "search_lang": language or "en",
            "country": (country or "us").lower(),
        }
        headers = {"Accept": "application/json", "X-Subscription-Token": self.settings.brave_search_api_key}
        return await self._request("GET", self.settings.brave_search_base_url, params=params, headers=headers, timeout=timeout)

    async def _search_deepseek(self, query: str, language: str, country: str | None, timeout: httpx.Timeout) -> dict:
        # NOTE: DeepSeek Search API request/response fields must be confirmed against the official
        # documentation before enabling; this provider is disabled by default.
        api_key = self.settings.deepseek_search_api_key or self.settings.deepseek_api_key
        headers = {"Accept": "application/json", "Authorization": f"Bearer {api_key}"}
        body = {
            "query": query,
            "count": self.settings.deepseek_search_count_per_query,
            "language": language,
            "country": country,
        }
        return await self._request("POST", self.settings.deepseek_search_base_url, headers=headers, json=body, timeout=timeout)
