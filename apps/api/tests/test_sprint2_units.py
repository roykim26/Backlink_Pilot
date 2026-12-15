from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.discovery.http import FetchError, fetch_public_url
from app.discovery.providers.base import ProviderError
from app.discovery.providers.csv import CsvProvider, parse_csv_candidates
from app.discovery.providers.rss import (
    FeedEntry,
    RssProvider,
    filter_entries_by_query,
    parse_feed_entries,
)
from app.discovery.providers.search import SearchApiProvider
from app.discovery.providers.seed import SeedProvider
from app.discovery.service import parse_url_list
from app.discovery.urls import UrlError, normalize_url, parse_safe_url, registrable_domain

REPO_ROOT = Path(__file__).resolve().parents[3]
PUBLIC_IP = "93.184.216.34"


async def _public_resolver(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


def _base_settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": "postgresql+psycopg://u:p@localhost:5432/test",
        "app_env": "test",
        "cookie_secure": False,
    }
    base.update(overrides)
    return Settings(**base)


# ---------------------------------------------------------------------------
# URL normalization & SSRF
# ---------------------------------------------------------------------------

def test_normalize_url_strips_tracking_default_port_fragment_and_sorts_query():
    result = normalize_url("HTTPS://Example.COM:443/a/b/?utm_source=x&gclid=1&b=2&a=1&utm_medium=y#frag")
    assert result.normalized_url == "https://example.com/a/b?a=1&b=2"
    assert result.host == "example.com"
    assert result.registrable_domain == "example.com"
    assert result.removed_tracking_params == ("utm_source", "gclid", "utm_medium")
    assert result.raw_url.startswith("HTTPS://Example.COM")


def test_normalize_url_keeps_business_params_root_slash_and_nondefault_port():
    r = normalize_url("http://example.com/?page=2&id=7")
    assert r.normalized_url == "http://example.com/?id=7&page=2"
    r = normalize_url("http://example.com:8080/path/")
    assert r.normalized_url == "http://example.com:8080/path"
    r = normalize_url("https://example.com/")
    assert r.normalized_url == "https://example.com/"


def test_normalize_url_idn_and_registrable_domains():
    r = normalize_url("https://例え.jp/path")
    assert r.host.startswith("xn--") and r.host.endswith(".jp")
    assert r.display_host == "例え.jp"
    assert "xn--" in r.normalized_url
    assert r.display_url.startswith("https://例え.jp/path")
    assert registrable_domain("sub.example.co.jp") == "example.co.jp"
    assert registrable_domain("www.example.com") == "example.com"
    assert registrable_domain("example.com") == "example.com"
    assert registrable_domain("www.example.org") == "example.org"


@pytest.mark.parametrize(
    "raw,expected_code",
    [
        ("ftp://example.com/x", "UNSUPPORTED_SCHEME"),
        ("javascript:alert(1)", "UNSUPPORTED_SCHEME"),
        ("http://127.0.0.1/x", "UNSAFE_HOST"),
        ("http://localhost/x", "UNSAFE_HOST"),
        ("http://169.254.169.254/latest/meta-data", "UNSAFE_HOST"),
        ("http://10.0.0.1/x", "UNSAFE_HOST"),
        ("http://[::1]/x", "UNSAFE_HOST"),
        ("http://user:pass@example.com/x", "USERINFO_NOT_ALLOWED"),
        ("http://metadata.google.internal/x", "UNSAFE_HOST"),
        ("http://intranet/x", "UNSAFE_HOST"),
        ("", "EMPTY_URL"),
        ("https://example.com/" + "a" * 5000, "URL_TOO_LONG"),
        ("https://exa mple.com/", "INVALID_URL"),
    ],
)
def test_parse_safe_url_blocks_ssrf_and_invalid(raw, expected_code):
    with pytest.raises(UrlError) as exc:
        parse_safe_url(raw)
    assert exc.value.code == expected_code


def test_parse_url_list_comments_commas_and_dedupe():
    raw = "# comment\nhttps://a.example/x\nhttps://b.example/y,https://a.example/x\n\n  https://c.example/z  "
    assert parse_url_list(raw) == ["https://a.example/x", "https://b.example/y", "https://c.example/z"]
    assert parse_url_list(None) == []


# ---------------------------------------------------------------------------
# Seed / CSV providers and sample data
# ---------------------------------------------------------------------------

def test_seed_provider_and_empty_error():
    async def run():
        res = await SeedProvider(["https://example.com/a", " ", "https://example.org/b"]).search("q", "ja", "JP")
        assert [c.raw_url for c in res.items] == ["https://example.com/a", "https://example.org/b"]
        assert res.items[0].metadata == {"seed": True}
        assert res.provider_detail == "seed_list"
        with pytest.raises(ProviderError) as exc:
            await SeedProvider([]).search("q", "ja", "JP")
        assert exc.value.code == "EMPTY_IMPORT"

    asyncio.run(run())


def test_csv_provider_sample_file_normalizes_to_two_unique_valid_urls():
    content = (REPO_ROOT / "database" / "seeds" / "sample_candidates.csv").read_text(encoding="utf-8")
    items, warnings = parse_csv_candidates(content, max_rows=500)
    assert len(items) == 6
    assert warnings == []
    assert items[0].title == "資格リソース集のサンプル"
    assert items[0].metadata["category"] == "exam_resources"
    assert items[0].metadata["opportunity_type"] == "resource_page"

    normalized, invalid = set(), []
    for item in items:
        try:
            normalized.add(normalize_url(item.raw_url).normalized_url)
        except UrlError as exc:
            invalid.append(exc.code)
    assert normalized == {"https://example.com/qualification-resources", "https://example.com/certification-directory", "https://example.org/study-links"}
    assert invalid == ["UNSUPPORTED_SCHEME", "UNSAFE_HOST"]

    # BOM + header aliases + max_rows warning
    bom_csv = "\ufeffLink,Title,Desc\nhttps://example.com/1,One,First\nhttps://example.com/2,Two,Second\n"
    items, warnings = parse_csv_candidates(bom_csv, max_rows=1)
    assert len(items) == 1 and items[0].title == "One" and items[0].description == "First"
    assert "超过单次上限" in warnings[0]
    with pytest.raises(ProviderError) as exc:
        parse_csv_candidates("url,title\n", max_rows=10)
    assert exc.value.code == "EMPTY_IMPORT"


def test_sample_seed_urls_file_parses_two_urls():
    raw = (REPO_ROOT / "database" / "seeds" / "sample_seed_urls.txt").read_text(encoding="utf-8")
    urls = parse_url_list(raw)
    assert urls == ["https://example.com/qualification-resources", "https://example.org/certification-directory"]


# ---------------------------------------------------------------------------
# RSS parsing/provider
# ---------------------------------------------------------------------------

def test_parse_sample_feed_and_doctype_rejection():
    xml = (REPO_ROOT / "database" / "seeds" / "sample_feed.xml").read_text(encoding="utf-8")
    entries = parse_feed_entries(xml, "https://example.com/feed.xml")
    assert [e.url for e in entries] == ["https://example.com/feed-item-1", "https://example.org/feed-item-2"]
    assert entries[0].title == "資格取得に役立つリンク集"
    matched = filter_entries_by_query(entries, "資格 リンク")
    assert [e.url for e in matched] == ["https://example.com/feed-item-1"]
    matched_en = filter_entries_by_query(entries, "certification")
    assert [e.url for e in matched_en] == ["https://example.org/feed-item-2"]

    with pytest.raises(ProviderError) as exc:
        parse_feed_entries('<!DOCTYPE rss [<!ENTITY x "y">]><rss><channel><item><link>https://example.com/x</link></item></channel></rss>', "https://example.com/")
    assert exc.value.code == "INVALID_FEED"


def test_parse_atom_feed_relative_links_and_html_cleanup():
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title>
    <entry><title>A &amp; B</title><link rel="alternate" href="/posts/1"/><summary>&lt;p&gt;Hello  &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</summary></entry>
    <entry><title>No link</title></entry></feed>"""
    entries = parse_feed_entries(atom, "https://example.com/feed.atom")
    assert len(entries) == 1
    assert entries[0].url == "https://example.com/posts/1"
    assert entries[0].title == "A & B"
    assert entries[0].description == "Hello world"


def _rss_provider(handler, settings, **kwargs):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return RssProvider(["https://example.com/feed.xml"], settings=settings, client=client, resolver=_public_resolver, **kwargs)


def test_rss_provider_fetches_mock_feed_and_filters():
    xml = (REPO_ROOT / "database" / "seeds" / "sample_feed.xml").read_text(encoding="utf-8")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, headers={"content-type": "application/rss+xml; charset=utf-8"}, text=xml)

    async def run():
        provider = _rss_provider(handler, _base_settings())
        result = await provider.search("certification", "en", "US")
        await provider.client.aclose()
        return result

    result = asyncio.run(run())
    assert seen["url"] == "https://example.com/feed.xml"
    assert len(result.items) == 1
    assert result.items[0].raw_url == "https://example.org/feed-item-2"
    assert result.metadata["feeds"][0]["success"] is True
    assert result.metadata["feeds"][0]["entries"] == 2
    assert result.metadata["feeds"][0]["matched"] == 1


def test_rss_provider_records_403_as_blocked():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    async def run():
        provider = _rss_provider(handler, _base_settings())
        result = await provider.search("certification", "en", "US")
        await provider.client.aclose()
        return result

    result = asyncio.run(run())
    assert result.items == []
    feed = result.metadata["feeds"][0]
    assert feed["success"] is False and feed["error_code"] == "FETCH_BLOCKED"
    assert result.metadata["errors"][0]["feed_url"] == "https://example.com/feed.xml"


# ---------------------------------------------------------------------------
# Search API provider (paid, default off)
# ---------------------------------------------------------------------------

def test_search_provider_disabled_by_default():
    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
        provider = SearchApiProvider(settings=_base_settings(), client=client)
        with pytest.raises(ProviderError) as exc:
            await provider.search("q", "en", "US")
        await client.aclose()
        assert exc.value.code == "SEARCH_PROVIDER_DISABLED"

    asyncio.run(run())


def test_brave_search_provider_request_and_parsing():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json={"web": {"results": [
            {"title": "T", "url": "https://example.com/a", "description": "D"},
            {"title": "No URL"},
        ]}})

    settings = _base_settings(
        search_provider="brave",
        brave_search_enabled=True,
        brave_search_api_key="brave-key",
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=10.0,
    )

    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        provider = SearchApiProvider(settings=settings, client=client)
        result = await provider.search("無料 掲載", "ja", "JP")
        await client.aclose()
        return result

    result = asyncio.run(run())
    assert "q=%E7%84%A1%E6%96%99+%E6%8E%B2%E8%BC%89" in captured["url"]
    assert captured["headers"]["x-subscription-token"] == "brave-key"
    assert "search_lang=ja" in captured["url"] and "country=jp" in captured["url"]
    assert [c.raw_url for c in result.items] == ["https://example.com/a"]
    assert result.items[0].metadata == {"search_provider": "brave"}


def test_brave_search_rate_limit_is_retryable():
    settings = _base_settings(
        search_provider="brave",
        brave_search_enabled=True,
        brave_search_api_key="brave-key",
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=10.0,
    )

    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(429, json={"error": "rate"})))
        provider = SearchApiProvider(settings=settings, client=client)
        with pytest.raises(ProviderError) as exc:
            await provider.search("q", "en", "US")
        await client.aclose()
        assert exc.value.code == "SEARCH_RATE_LIMITED"
        assert exc.value.retryable is True

    asyncio.run(run())


def test_deepseek_search_request_shape():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"results": [{"url": "https://example.org/x", "title": "X"}]})

    settings = _base_settings(
        search_provider="deepseek",
        deepseek_search_enabled=True,
        deepseek_search_api_key="ds-key",
        deepseek_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=10.0,
    )

    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        provider = SearchApiProvider(settings=settings, client=client)
        result = await provider.search("無料 掲載", "ja", "JP")
        await client.aclose()
        return result

    result = asyncio.run(run())
    assert captured["method"] == "POST"
    assert captured["auth"] == "Bearer ds-key"
    assert captured["body"] == {"query": "無料 掲載", "count": settings.deepseek_search_count_per_query, "language": "ja", "country": "JP"}
    assert [c.raw_url for c in result.items] == ["https://example.org/x"]


# ---------------------------------------------------------------------------
# Safe HTTP fetch: redirect SSRF, DNS-to-private, size cap, 403 no-retry
# ---------------------------------------------------------------------------

def test_fetch_rejects_redirect_to_private_ip_without_following():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://127.0.0.1/internal"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url(
                    "https://example.com/start",
                    client=client,
                    settings=_base_settings(),
                    resolver=_public_resolver,
                )
            return exc.value

    error = asyncio.run(run())
    assert error.code == "UNSAFE_HOST"
    assert len(requests) == 1


def test_fetch_rejects_dns_resolving_to_private_ip():
    called = []

    async def private_resolver(host: str, port: int) -> list[str]:
        return ["10.0.0.5"]

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(str(request.url))
        return httpx.Response(200, text="should never be requested")

    async def run():
        settings = _base_settings(fetch_max_redirects=0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url("https://example.com/x", client=client, settings=settings, resolver=private_resolver)
            return exc.value

    error = asyncio.run(run())
    assert error.code == "UNSAFE_HOST" and error.retryable is False
    assert called == []


def test_fetch_enforces_size_cap_and_blocks_403():
    def big_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 5000)

    def forbidden_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="blocked")

    async def run():
        settings = _base_settings()
        async with httpx.AsyncClient(transport=httpx.MockTransport(big_handler)) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url(
                    "https://example.com/big", client=client, settings=settings, resolver=_public_resolver, max_bytes=1000
                )
            assert exc.value.code == "RESPONSE_TOO_LARGE" and exc.value.retryable is False
        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden_handler)) as client:
            with pytest.raises(FetchError) as exc2:
                await fetch_public_url("https://example.com/forbidden", client=client, settings=settings, resolver=_public_resolver)
            assert exc2.value.code == "FETCH_BLOCKED" and exc2.value.retryable is False

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Settings safety validation
# ---------------------------------------------------------------------------

def test_settings_hard_constraints_and_paid_api_guards():
    with pytest.raises(ValidationError):
        _base_settings(auto_submit_enabled=True)
    with pytest.raises(ValidationError):
        _base_settings(auto_register_enabled=True)
    with pytest.raises(ValidationError):
        _base_settings(auto_email_enabled=True)
    with pytest.raises(ValidationError):
        _base_settings(app_env="production", cookie_secure=False)
    with pytest.raises(ValidationError):
        _base_settings(search_provider="brave", brave_search_enabled=True, brave_search_api_key="k", brave_search_daily_limit=10)
    with pytest.raises(ValidationError):
        _base_settings(search_provider="deepseek", deepseek_search_enabled=False)
    with pytest.raises(ValidationError):
        _base_settings(secret_key="CHANGE_ME_long_random_secret_value_123")
    # Paid provider fully configured passes
    s = _base_settings(
        search_provider="brave",
        brave_search_enabled=True,
        brave_search_api_key="k",
        brave_search_daily_limit=10,
        external_api_daily_cost_limit_usd=1.0,
        external_api_monthly_cost_limit_usd=10.0,
    )
    assert s.search_provider == "brave"
