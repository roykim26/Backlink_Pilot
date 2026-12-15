from __future__ import annotations

from app.discovery.providers.base import DiscoveryProvider, ProviderError
from app.discovery.types import Candidate, DiscoveryResult


class SeedProvider(DiscoveryProvider):
    name = "seed"
    provider_detail = "seed_list"

    def __init__(self, seed_urls: list[str]) -> None:
        self.seed_urls = seed_urls

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        if not self.seed_urls:
            raise ProviderError("EMPTY_IMPORT", "种子清单为空：请在请求里提供 seed_urls 或配置 SEED_URLS", retryable=False)
        items = [
            Candidate(
                raw_url=raw.strip(),
                source_url=raw.strip(),
                position=index,
                metadata={"seed": True},
            )
            for index, raw in enumerate(self.seed_urls, start=1)
            if raw and raw.strip()
        ]
        if not items:
            raise ProviderError("EMPTY_IMPORT", "种子清单为空", retryable=False)
        return DiscoveryResult(provider=self.name, provider_detail=self.provider_detail, query=query, items=items)
