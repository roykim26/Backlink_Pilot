from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Candidate:
    raw_url: str
    title: str | None = None
    description: str | None = None
    source_url: str | None = None
    position: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DiscoveryResult:
    provider: str
    query: str
    items: list[Candidate] = field(default_factory=list)
    provider_detail: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
