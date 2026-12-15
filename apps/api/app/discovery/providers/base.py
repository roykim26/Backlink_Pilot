from __future__ import annotations

from typing import Any

from app.discovery.types import DiscoveryResult


class ProviderError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool = True, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details


class DiscoveryProvider:
    """Provider adapter interface (spec 5.1)."""

    name: str = "base"
    provider_detail: str = "base"

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        raise NotImplementedError
