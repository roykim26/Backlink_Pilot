from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html import unescape
from urllib.parse import urljoin

import httpx

from app.config import Settings
from app.discovery.http import FetchError, Resolver, fetch_public_url
from app.discovery.providers.base import DiscoveryProvider, ProviderError
from app.discovery.types import Candidate, DiscoveryResult

TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


@dataclass
class FeedEntry:
    url: str
    title: str | None
    description: str | None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _clean_text(value: str | None, limit: int) -> str | None:
    if not value:
        return None
    text = unescape(TAG_RE.sub(" ", value))
    text = SPACE_RE.sub(" ", text).strip()
    return text[:limit] if text else None


def _child_text(element: ET.Element, names: tuple[str, ...]) -> str | None:
    for child in element:
        if _local_name(child.tag) in names:
            if child.text and child.text.strip():
                return child.text
            for grand in child:
                if grand.text and grand.text.strip():
                    return grand.text
    return None


def parse_feed_entries(xml_text: str, base_url: str) -> list[FeedEntry]:
    if not xml_text or not xml_text.strip():
        raise ProviderError("INVALID_FEED", "RSS/Atom 内容为空", retryable=False)
    if "<!DOCTYPE" in xml_text.upper():
        raise ProviderError("INVALID_FEED", "RSS/Atom 不允许包含 DOCTYPE 声明", retryable=False)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ProviderError("INVALID_FEED", "RSS/Atom 解析失败", retryable=False) from exc

    root_name = _local_name(root.tag)
    entries: list[FeedEntry] = []
    if root_name == "feed":
        raw_nodes = [child for child in root if _local_name(child.tag) == "entry"]
        for node in raw_nodes:
            link = None
            for child in node:
                if _local_name(child.tag) != "link":
                    continue
                rel = (child.attrib.get("rel") or "alternate").lower()
                href = child.attrib.get("href")
                if href and rel in {"alternate", ""}:
                    link = href.strip()
                    break
                if child.text and child.text.strip() and link is None:
                    link = child.text.strip()
            if not link:
                continue
            entries.append(
                FeedEntry(
                    url=urljoin(base_url, link),
                    title=_clean_text(_child_text(node, ("title",)), 500),
                    description=_clean_text(_child_text(node, ("summary", "content", "subtitle")), 2000),
                )
            )
    else:
        # RSS 2.0: rss/channel/item; RSS 1.0/RDF: rdf/item
        nodes = [child for child in root.iter() if _local_name(child.tag) == "item"]
        for node in nodes:
            link = _child_text(node, ("link",))
            if not link:
                guid = _child_text(node, ("guid",))
                if guid and (guid.strip().startswith("http://") or guid.strip().startswith("https://")):
                    link = guid
            if not link:
                continue
            entries.append(
                FeedEntry(
                    url=urljoin(base_url, link.strip()),
                    title=_clean_text(_child_text(node, ("title",)), 500),
                    description=_clean_text(_child_text(node, ("description", "encoded", "summary")), 2000),
                )
            )
    return entries


def filter_entries_by_query(entries: list[FeedEntry], query: str) -> list[FeedEntry]:
    tokens = [tok.casefold() for tok in re.split(r"\s+", (query or "").strip()) if tok]
    if not tokens:
        return entries
    matched: list[FeedEntry] = []
    for entry in entries:
        haystack = f"{entry.title or ''} {entry.description or ''} {entry.url}".casefold()
        if any(token in haystack for token in tokens):
            matched.append(entry)
    return matched


class RssProvider(DiscoveryProvider):
    name = "rss"
    provider_detail = "rss_atom"

    def __init__(
        self,
        feed_urls: list[str],
        *,
        settings: Settings,
        client: httpx.AsyncClient,
        resolver: Resolver | None = None,
        max_entries_per_feed: int = 50,
    ) -> None:
        self.feed_urls = feed_urls
        self.settings = settings
        self.client = client
        self.resolver = resolver
        self.max_entries_per_feed = max_entries_per_feed

    async def search(
        self,
        query: str,
        language: str,
        country: str | None,
        page_token: str | None = None,
    ) -> DiscoveryResult:
        if not self.feed_urls:
            raise ProviderError("EMPTY_IMPORT", "RSS 源列表为空：请提供 feed_urls 或配置 RSS_FEED_URLS", retryable=False)
        candidates: list[Candidate] = []
        feed_results: list[dict] = []
        for feed_url in self.feed_urls:
            record: dict = {"feed_url": feed_url, "success": False, "entries": 0, "matched": 0}
            try:
                response = await fetch_public_url(
                    feed_url,
                    client=self.client,
                    settings=self.settings,
                    resolver=self.resolver,
                    accept="application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.1",
                )
                entries = parse_feed_entries(response.text, response.url)
                record["final_url"] = response.url
                record["entries"] = len(entries)
                entries = entries[: self.max_entries_per_feed]
                matched = filter_entries_by_query(entries, query)
                record["matched"] = len(matched)
                record["success"] = True
                for entry in matched:
                    candidates.append(
                        Candidate(
                            raw_url=entry.url,
                            title=entry.title,
                            description=entry.description,
                            source_url=response.url,
                            metadata={"feed_url": feed_url, "feed_final_url": response.url},
                        )
                    )
            except FetchError as exc:
                record["error_code"] = exc.code
                record["error"] = exc.message
                record["retryable"] = exc.retryable
            except ProviderError as exc:
                record["error_code"] = exc.code
                record["error"] = exc.message
                record["retryable"] = exc.retryable
            feed_results.append(record)

        for index, candidate in enumerate(candidates, start=1):
            candidate.position = index
        return DiscoveryResult(
            provider=self.name,
            provider_detail=self.provider_detail,
            query=query,
            items=candidates,
            metadata={"feeds": feed_results, "errors": [r for r in feed_results if not r["success"]]},
        )
