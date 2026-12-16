from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from app.analysis.service import _snapshot_page_from_storage, evaluate_opportunity
from app.config import Settings
from app.fetching.extract import extract_html
from app.models import Domain, Opportunity, PageSnapshot
from app.risk_engine.inference import infer_policy
from app.risk_engine.rules import evaluate_risks

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": "postgresql+psycopg://u:p@localhost:5432/test",
        "app_env": "test",
        "cookie_secure": False,
        "ai_enabled": False,
        "external_api_daily_cost_limit_usd": 0.0,
        "external_api_monthly_cost_limit_usd": 0.0,
    }
    base.update(overrides)
    return Settings(**base)


def _opp(url: str, title: str = "", description: str = "", source: str = "seed"):
    return SimpleNamespace(
        id=uuid4(),
        normalized_url=url,
        page_title=title,
        page_description=description,
        discovery_source=source,
        opportunity_type="other",
    )


def _resource_html(extra_text: str = "") -> str:
    links = "".join(
        f'<li><a href="https://partner{i}.example.org/study">Partner {i}</a></li>' for i in range(12)
    )
    return f'''<!doctype html><html lang="ja"><head>
      <title>資格情報 リンク集 | 大学 技術部</title>
      <meta name="description" content="技術系資格に役立つ外部サイトのリンク集です。">
    </head><body>
      <h1>資格情報リンク集</h1>
      <p>技術者の資格取得に役立つサイトを集めました。{extra_text}</p>
      <ul>{links}</ul>
      <a href="https://www.tech.eng.osaka-u.ac.jp/contact">お問い合わせ</a>
    </body></html>'''


def test_extract_forms_mailto_and_submission_links():
    html = '''<html lang="ja"><body>
      <form action="/search" method="get"><input name="q"><button type="submit">検索</button></form>
      <form action="/contact/entry" method="post">
        <input name="url"><input type="email" name="email"><textarea name="message"></textarea>
        <button type="submit">送信</button>
      </form>
      <a href="mailto:Info@Example.com?subject=hello">mail</a>
      <a href="/contact">お問い合わせ</a>
      <a href="https://b.hatena.ne.jp/entry/s/example.com/links/">はてなブックマーク</a>
    </body></html>'''
    page = extract_html(html, "https://www.tech.eng.osaka-u.ac.jp/links/")
    assert page.form_count == 2
    assert len(page.search_forms()) == 1
    assert len(page.submission_forms()) == 1
    assert page.mailto_emails == ["info@example.com"]
    assert any(url.endswith("/contact") for url in page.submission_links)
    assert not any("b.hatena.ne.jp" in url for url in page.submission_links)


def test_inference_infers_public_resource_page_with_evidence():
    url = "https://www.tech.eng.osaka-u.ac.jp/links/"
    opp = _opp(url, "資格情報 リンク集 | 大学 技術部")
    page = extract_html(_resource_html(), url)
    risk = evaluate_risks(opp, page, host="www.tech.eng.osaka-u.ac.jp")
    assert risk.hard_block is False
    assert risk.free_status == "unknown" and risk.exchange_status == "unknown" and risk.automation_policy == "unknown"

    assessment = infer_policy(opp, page, host="www.tech.eng.osaka-u.ac.jp", risk=risk)
    assert assessment.opportunity_type == "resource_page"
    assert assessment.free_status == "free"
    assert assessment.exchange_status == "no_exchange"
    assert assessment.automation_policy == "manual_only"
    assert assessment.submission_method == "editorial"
    assert assessment.uncertainties == []
    assert assessment.items["free_status"]["status"] == "inferred"
    assert "自动推断" in assessment.items["free_status"]["basis"]
    assert assessment.items["exchange_status"]["status"] == "inferred"
    assert assessment.items["automation_policy"]["status"] == "policy_default"
    assert "お問い合わせ" in assessment.items["submission_method"]["basis"] or "contact" in assessment.items["submission_method"]["basis"]
    payload = assessment.to_dict()
    assert payload["version"] == "policy-auto-v1"
    assert payload["decision"] == "auto_inferred"
    assert set(payload["items"]) == {"opportunity_type", "submission_method", "free_status", "exchange_status", "automation_policy"}


def test_inference_leaves_plain_unknown_page_uncertain():
    url = "https://acme-consulting.com/services"
    opp = _opp(url, "Acme Consulting Services")
    page = extract_html('<html lang="en"><head><title>Acme Consulting Services</title></head><body><h1>Consulting</h1><p>We provide business consulting.</p></body></html>', url)
    risk = evaluate_risks(opp, page, host="acme-consulting.com")
    assert risk.hard_block is False
    assessment = infer_policy(opp, page, host="acme-consulting.com", risk=risk)
    assert assessment.opportunity_type == "other"
    assert assessment.free_status == "unknown"
    assert assessment.exchange_status == "unknown"
    assert assessment.submission_method == "manual"
    assert assessment.automation_policy == "manual_only"
    assert set(assessment.uncertainties) == {"free_status", "exchange_status"}
    assert assessment.to_dict()["decision"] == "partially_inferred"


def test_inference_preserves_explicit_page_statements():
    url = "https://example.ac.jp/links"
    html = '''<html lang="ja"><head><title>無料リンク集</title>
      <meta name="description" content="無料掲載を受け付けています。"></head><body>
      <h1>無料リンク集</h1><p>無料掲載・相互リンク不要・APIでの投稿可能です。</p>
      <a href="https://example.ac.jp/contact">お問い合わせ</a>
    </body></html>'''
    opp = _opp(url, "無料リンク集")
    page = extract_html(html, url)
    risk = evaluate_risks(opp, page, host="example.ac.jp")
    assert risk.hard_block is False
    assert risk.free_status == "free" and risk.exchange_status == "no_exchange" and risk.automation_policy == "allowed"
    assessment = infer_policy(opp, page, host="example.ac.jp", risk=risk)
    assert assessment.free_status == "free" and assessment.items["free_status"]["status"] == "explicit"
    assert assessment.exchange_status == "no_exchange" and assessment.items["exchange_status"]["status"] == "explicit"
    assert assessment.automation_policy == "allowed" and assessment.items["automation_policy"]["status"] == "explicit"
    assert assessment.submission_method == "api"


def test_inference_never_overrides_hard_block():
    url = "https://paid-links.example.com/links"
    html = '<html lang="ja"><head><title>有料掲載のご案内</title></head><body><h1>掲載について</h1><p>有料掲載のみ受け付けています。掲載料は月額5000円です。</p></body></html>'
    opp = _opp(url, "有料掲載のご案内")
    page = extract_html(html, url)
    risk = evaluate_risks(opp, page, host="paid-links.example.com")
    assert risk.hard_block is True and risk.hard_block_reason == "PAID_LINK_REQUIRED"
    assessment = infer_policy(opp, page, host="paid-links.example.com", risk=risk)
    assert assessment.free_status == risk.free_status
    assert assessment.exchange_status == risk.exchange_status
    assert assessment.automation_policy == risk.automation_policy
    assert assessment.items == {}
    assert any("硬性规则" in note for note in assessment.notes)


def test_snapshot_storage_roundtrip_keeps_forms_and_emails():
    html = '<html lang="ja"><body><form action="/entry" method="post"><input name="url"><input type="email" name="email"><textarea name="message"></textarea><button>送信</button></form><a href="mailto:info@example.jp">mail</a></body></html>'
    page = extract_html(html, "https://example.jp/add")
    snapshot = SimpleNamespace(extracted=page.to_storage(), title=page.title, description=page.description, language=page.language)
    restored = _snapshot_page_from_storage(snapshot)
    assert len(restored.submission_forms()) == 1
    assert restored.submission_forms()[0].action.endswith("/entry")
    assert restored.mailto_emails == ["info@example.jp"]


def test_evaluate_pipeline_auto_infers_and_never_auto_approves(db):
    domain = Domain(domain="www.tech.eng.osaka-u.ac.jp", registrable_domain="osaka-u.ac.jp", domain_status="active")
    db.add(domain)
    db.flush()
    url = "https://www.tech.eng.osaka-u.ac.jp/links/"
    opp = Opportunity(
        domain_id=domain.id,
        source_url=url,
        normalized_url=url,
        page_title="資格情報 リンク集 | 大学 技術部",
        page_description="技術系資格に役立つ外部サイトのリンク集です。",
        discovery_source="seed",
        opportunity_type="other",
        language="ja",
    )
    db.add(opp)
    db.flush()
    page = extract_html(_resource_html(), url)
    db.add(
        PageSnapshot(
            opportunity_id=opp.id,
            url=url,
            final_url=url,
            http_status=200,
            fetch_status="success",
            content_hash="deadbeef",
            title=page.title,
            description=page.description,
            language=page.language,
            extracted=page.to_storage(),
            fetched_at=NOW,
        )
    )
    opp.page_status = "fetched"
    db.commit()
    db.refresh(opp)

    outcome = asyncio.run(evaluate_opportunity(db, _settings(), opp.id, now=NOW))
    db.expire_all()
    opp = db.get(Opportunity, opp.id)
    assert outcome.status == "evaluated"
    assert opp.hard_block_reason is None
    assert opp.opportunity_type == "resource_page"
    assert opp.free_status == "free"
    assert opp.exchange_status == "no_exchange"
    assert opp.automation_policy == "manual_only"
    assert opp.submission_method == "editorial"
    # 机器推断不是人工核实，无法确认的自动推断保持待人工调研
    assert opp.review_status == "needs_review"
    assert opp.review_status != "approved"
    bd = opp.score_breakdown
    assert bd["auto_approved"] is False
    assert bd["uncertainties"] == []
    pa = bd["policy_assessment"]
    assert pa["decision"] == "auto_inferred"
    assert pa["items"]["free_status"]["status"] == "inferred"
    assert pa["items"]["exchange_status"]["value"] == "no_exchange"
    assert pa["items"]["automation_policy"]["value"] == "manual_only"
