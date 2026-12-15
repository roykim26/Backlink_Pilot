from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from app.ai.deepseek import call_deepseek, estimate_cost
from app.ai.prompt import SYSTEM_PROMPT, build_input, validate_ai_output
from app.config import Settings
from app.fetching.extract import extract_html
from app.fetching.fetcher import detect_captcha
from app.risk_engine.rules import BLACKLIST_REASON_CODES, evaluate_risks
from app.scoring.model import SCORE_WEIGHTS, band_for_score, score_rules, weighted_total

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


class Dummy:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def _settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": "postgresql+psycopg://u:p@localhost:5432/test",
        "app_env": "test",
        "cookie_secure": False,
        "ai_enabled": True,
        "deepseek_api_key": "sk-test-key",
        "ai_daily_request_limit": 10,
        "external_api_daily_cost_limit_usd": 1.0,
        "external_api_monthly_cost_limit_usd": 10.0,
    }
    base.update(overrides)
    return Settings(**base)


def _valid_ai_payload(**overrides):
    payload = {
        "relevance_score": 80,
        "content_quality_score": 75,
        "site_legitimacy_score": 70,
        "technical_quality_score": 85,
        "link_environment_score": 80,
        "submission_value_score": 75,
        "total_score": 78,
        "free_status": "free",
        "exchange_status": "no_exchange",
        "automation_policy": "manual_only",
        "risk_flags": ["manual_submission_only"],
        "hard_block": False,
        "decision": "recommend_approve",
        "evidence": [{"claim": "無料掲載", "source_url": "https://example.com/x", "confidence": 0.8}],
        "reasoning_summary": "ページ内容は関連性が高い。",
        "confidence": 0.75,
    }
    payload.update(overrides)
    return payload


# ---------------- extraction / captcha ----------------

def test_extract_html_captures_core_fields_and_external_links():
    html = """<!doctype html><html lang="ja"><head>
      <title>英語学習に役立つ無料リンク集 | Study Portal</title>
      <meta name="description" content="高校生向けの英語学習サイトを無料で掲載できるリンク集です。">
      <meta name="robots" content="index,follow">
      <link rel="canonical" href="https://example.com/links">
      <script>var x = '<a href="https://evil.com">bad</a>';</script>
    </head><body>
      <h1>無料リンク集</h1><h2>掲載方法</h2>
      <p>無料掲載を希望する方は、お問い合わせページからご連絡ください。相互リンク不要です。</p>
      <a rel="nofollow" href="https://other.org/page">Other Site</a>
      <a href="https://example.com/contact">お問い合わせ</a>
      <a href="https://example.com/about">運営者情報</a>
      <a href="https://example.com/privacy">プライバシーポリシー</a>
      <a href="https://example.com/login">ログイン</a>
      <form><input name="url"></form>
    </body></html>"""
    page = extract_html(html, "https://example.com/links")
    assert page.title.startswith("英語学習")
    assert "英語学習サイト" in page.description
    assert page.language == "ja"
    assert "index" in page.meta_robots
    assert page.canonical_url == "https://example.com/links"
    assert page.headings[0] == "無料リンク集"
    assert "evil.com" not in page.to_storage()["text_excerpt"]
    ext = page.external_links()
    assert len(ext) == 1 and ext[0].href == "https://other.org/page" and "nofollow" in ext[0].rels
    assert page.nofollow_external_count() == 1
    assert page.form_count == 1
    assert page.has_contact_link and page.has_about_link and page.has_privacy_link and page.has_login_link
    storage = page.to_storage()
    assert storage["external_links_count"] == 1
    assert storage["has_privacy_link"] is True


def test_detect_captcha_markers():
    assert detect_captcha("<div class='g-recaptcha'></div>") is not None
    assert detect_captcha("<title>Just a moment...</title>") is not None
    assert detect_captcha("<html><body>普通のページです</body></html>") is None


# ---------------- risk rules ----------------

def _page(text="", title="", desc="", headings=None, links=None):
    return Dummy(
        title=title,
        description=desc,
        headings=headings or [],
        text=text,
        links=links or [],
        language="ja",
        meta_robots="",
        canonical_url=None,
        form_count=0,
        has_contact_link=False,
        has_about_link=False,
        has_privacy_link=False,
        has_login_link=False,
        external_links=lambda: [],
        internal_links=lambda: [],
        nofollow_external_count=lambda: 0,
        sponsored_count=lambda: 0,
        text_excerpt=lambda limit=6000: text[:limit],
    )


def _opp(url="https://example.com/links", host="example.com", **kw):
    return Dummy(
        normalized_url=url,
        source_url=url,
        page_title=kw.get("page_title"),
        page_description=kw.get("page_description"),
        discovery_query=kw.get("discovery_query"),
        category=kw.get("category"),
        language="ja",
        opportunity_type=kw.get("opportunity_type", "resource_page"),
        risk_flags=[],
        hard_block_reason=None,
        domain_id=host,
    )


def test_paid_requires_hard_block_en_and_ja():
    for text in ("This is a paid guest post opportunity", "有料掲載のご案内です。掲載料は月額5000円です"):
        res = evaluate_risks(_opp(), _page(text=text), host="example.com", now=NOW)
        assert res.hard_block is True
        assert res.hard_block_reason == "PAID_LINK_REQUIRED"
        assert "PAID_LINK_REQUIRED" in res.risk_flags
    assert "PAID_LINK_REQUIRED" in BLACKLIST_REASON_CODES


def test_exchange_link_selling_spam_scam_rules():
    cases = {
        "We accept link exchange with our partners": "LINK_EXCHANGE_REQUIRED",
        "相互リンクを募集しています": "LINK_EXCHANGE_REQUIRED",
        "We sell links on this page": "LINK_SELLING",
        "Best casino gambling site": "SPAM_CONTENT",
        "This page is a malware scam warning": "MALWARE_OR_SCAM",
        "Free backlinks generator and link farm": "IRRELEVANT_LOW_VALUE",
    }
    for text, reason in cases.items():
        res = evaluate_risks(_opp(), _page(text=text), host="example.com", now=NOW)
        assert res.hard_block is True, text
        assert res.hard_block_reason == reason, (text, res.hard_block_reason)


def test_blacklist_precedence_and_whitelist_cannot_bypass():
    black = Dummy(domain="spam.example.com", reason_code="MANUAL_BLOCK", expires_at=None)
    res = evaluate_risks(_opp(host="spam.example.com"), _page(text="free submission 無料掲載"), host="spam.example.com", blacklist_entries=[black], now=NOW)
    assert res.hard_block and res.hard_block_reason == "MANUAL_BLOCK" and "BLACKLISTED" in res.risk_flags
    expired = Dummy(domain="spam.example.com", reason_code="MANUAL_BLOCK", expires_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
    res2 = evaluate_risks(_opp(host="spam.example.com"), _page(text="無料掲載 相互リンク不要"), host="spam.example.com", blacklist_entries=[expired], now=NOW)
    assert res2.hard_block is False

    white = Dummy(domain="example.com", reason_code="TRUSTED", expires_at=None)
    res3 = evaluate_risks(_opp(), _page(text="有料掲載"), host="example.com", whitelist_entries=[white], now=NOW)
    assert res3.hard_block is True and res3.hard_block_reason == "PAID_LINK_REQUIRED"
    assert "WHITELISTED" in res3.risk_flags

    res4 = evaluate_risks(_opp(), _page(text="無料掲載 相互リンク不要 手動投稿のみ"), host="example.com", whitelist_entries=[white], now=NOW)
    assert res4.hard_block is False
    assert res4.free_status == "free"
    assert res4.exchange_status == "no_exchange"
    assert res4.automation_policy == "manual_only"
    assert "WHITELISTED" in res4.risk_flags


def test_automation_policy_variants():
    prohibited = evaluate_risks(_opp(), _page(text="No automated submissions are allowed."), host="example.com", now=NOW)
    assert prohibited.hard_block is True and prohibited.automation_policy == "prohibited" and prohibited.hard_block_reason == "AUTOMATION_PROHIBITED"
    manual = evaluate_risks(_opp(), _page(text="Manual submission only."), host="example.com", now=NOW)
    assert manual.hard_block is False and manual.automation_policy == "manual_only"
    allowed = evaluate_risks(_opp(), _page(text="API available for submissions."), host="example.com", now=NOW)
    assert allowed.automation_policy == "allowed"
    unknown = evaluate_risks(_opp(), _page(text="普通の紹介ページです。"), host="example.com", now=NOW)
    assert unknown.free_status == "unknown" and unknown.exchange_status == "unknown" and unknown.automation_policy == "unknown"


# ---------------- scoring ----------------

def test_weights_and_bands():
    assert sum(SCORE_WEIGHTS.values()) == 100
    assert band_for_score(90)[0] == "high_priority_human_review"
    assert band_for_score(85)[0] == "high_priority_human_review"
    assert band_for_score(84.9)[0] == "normal_human_review"
    assert band_for_score(70)[0] == "normal_human_review"
    assert band_for_score(50)[0] == "needs_more_research"
    assert band_for_score(49.9)[0] == "suggest_reject"
    assert weighted_total({"relevance": 100, "content_quality": 100}) == 45.0
    assert band_for_score(0)[1]


def test_rule_score_hard_block_is_zero_and_good_page_scores_higher():
    html_long = "<p>" + "英語学習のための無料リンク集です。" * 120 + "</p>"
    good = extract_html(
        f"<html lang='ja'><head><title>英語学習 無料リンク集</title><meta name='description' content='英語学習に役立つ無料リンク集です。掲載は無料です。'></head><body><h1>英語学習</h1><h2>掲載</h2>{html_long}<a href='https://example.com/contact'>contact</a><a href='https://example.com/about'>about</a><a href='https://example.com/privacy'>privacy</a><form></form></body></html>",
        "https://example.com/links",
    )
    opp = _opp(discovery_query="英語学習 リンク集")
    good_score = score_rules(opp, good, free_status="free", exchange_status="no_exchange", automation_policy="manual_only", hard_block=False, whitelisted=False, risk_flags=[])
    bad_score = score_rules(opp, good, free_status="paid", exchange_status="unknown", automation_policy="unknown", hard_block=True, whitelisted=False, risk_flags=["PAID_LINK_REQUIRED"])
    assert good_score.total > bad_score.total
    assert bad_score.total == 0.0
    assert 0 <= good_score.total <= 100
    assert good_score.dimensions["submission_value"] > bad_score.dimensions["submission_value"]


# ---------------- AI prompt / deepseek ----------------

def test_build_input_and_validate_ai_output():
    page = _page(text="無料掲載", title="無料リンク集", desc="desc")
    payload = build_input(_opp(), page, {"domain": "example.com", "hard_block": False}, max_chars=3000)
    assert payload["domain"] == "example.com"
    assert payload["url"] == "https://example.com/links"
    assert "rule_engine" in payload
    assert "advisory" in SYSTEM_PROMPT.lower()
    cleaned, errors = validate_ai_output(_valid_ai_payload())
    assert errors == [] and cleaned["total_score"] == 78
    cleaned, errors = validate_ai_output(_valid_ai_payload(total_score=101, decision="auto_approve", free_status="cheap"))
    assert cleaned is None and any("total_score" in e for e in errors) and any("decision" in e for e in errors) and any("free_status" in e for e in errors)
    _, errors = validate_ai_output({"decision": "needs_review"})
    assert len(errors) > 5


def test_call_deepseek_success_and_error_variants():
    async def run():
        settings = _settings()

        def ok_handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["Authorization"] == "Bearer sk-test-key"
            body = json.loads(request.content)
            assert body["response_format"] == {"type": "json_object"}
            content = chr(96) * 3 + "json\n" + json.dumps(_valid_ai_payload(), ensure_ascii=False) + "\n" + chr(96) * 3
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
            result = await call_deepseek(settings, {"url": "https://example.com"}, client=client)
        assert result.status == "success" and result.parsed["total_score"] == 78
        assert result.confidence == 0.75
        assert result.input_tokens == 1000 and result.output_tokens == 500
        assert result.cost_usd == estimate_cost(settings, 1000, 500)
        assert result.cost_usd > 0

        def err_handler(request):
            return httpx.Response(500, json={"error": "boom"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as client:
            failed = await call_deepseek(settings, {"url": "x"}, client=client)
        assert failed.status == "failed" and "500" in failed.error_message

        def bad_json_handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(bad_json_handler)) as client:
            invalid = await call_deepseek(settings, {"url": "x"}, client=client)
        assert invalid.status == "invalid"

        def invalid_schema_handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"decision": "needs_review"})}}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(invalid_schema_handler)) as client:
            schema_bad = await call_deepseek(settings, {"url": "x"}, client=client)
        assert schema_bad.status == "invalid" and schema_bad.validation_errors

        def timeout_handler(request):
            raise httpx.ReadTimeout("timeout")
        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
            timed = await call_deepseek(settings, {"url": "x"}, client=client)
        assert timed.status == "failed" and "超时" in timed.error_message

    asyncio.run(run())
