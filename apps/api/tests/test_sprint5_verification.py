from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.discovery.http import FetchedResponse
from app.fetching.extract import extract_html
from app.fetching.fetcher import PageFetchOutcome
from app.models import Backlink, Domain, LinkCheck, NotificationLog, Opportunity
from app.verification.service import (
    CANONICAL_MISMATCH_RISK_FLAG,
    _clean_rel,
    find_target_link,
    is_canonical_mismatch,
    link_matches_target,
    normalize_link_target,
    page_has_noindex,
    verify_backlink,
)
from tests.conftest import make_user

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _ok(url: str, html: str, *, status: int = 200, final_url: str | None = None, headers: dict[str, str] | None = None) -> PageFetchOutcome:
    resolved = final_url or url
    response = FetchedResponse(
        url=resolved,
        status_code=status,
        headers=headers or {"content-type": "text/html; charset=utf-8"},
        content=html.encode("utf-8"),
        text=html,
        content_type="text/html; charset=utf-8",
    )
    return PageFetchOutcome(kind="ok", url=url, status_code=status, response=response, final_url=resolved)


def _failure(url: str, kind: str, error_code: str, *, status_code: int | None = None) -> PageFetchOutcome:
    return PageFetchOutcome(kind=kind, url=url, error_code=error_code, message=error_code.lower(), status_code=status_code)


def _make_backlink(db, *, host="links-example.com", page="/links", target="https://shikakucheck.com/", rel=None) -> Backlink:
    domain = db.scalar(select(Domain).where(Domain.domain == host))
    if domain is None:
        domain = Domain(domain=host, registrable_domain=host.split(".", 1)[-1], domain_status="active")
        db.add(domain)
        db.flush()
    url = f"https://{host}{page}"
    opp = Opportunity(
        domain_id=domain.id,
        source_url=url,
        normalized_url=url,
        discovery_source="seed",
        opportunity_type="resource_page",
        page_status="fetched",
        review_status="approved",
    )
    db.add(opp)
    db.flush()
    backlink = Backlink(
        opportunity_id=opp.id,
        referring_page_url=url,
        target_url=target,
        rel_values=rel or [],
        link_status="uncertain",
        indexability="unknown",
    )
    db.add(backlink)
    db.commit()
    db.refresh(backlink)
    return backlink


# ---------------- pure unit tests ----------------

def test_normalize_link_target_variants_and_no_false_matches():
    assert normalize_link_target("https://www.ShikakuCheck.com/") == normalize_link_target("http://shikakucheck.com")
    assert normalize_link_target("https://shikakucheck.com/path/") == normalize_link_target("https://shikakucheck.com/path")
    assert normalize_link_target("https://shikakucheck.com/?b=2&a=1#top") == normalize_link_target("https://shikakucheck.com/?a=1&b=2")
    # 不同路径、不同业务参数、不同子域都不能误判为同一目标
    assert normalize_link_target("https://shikakucheck.com/path") != normalize_link_target("https://shikakucheck.com/path2")
    assert normalize_link_target("https://shikakucheck.com/?a=1") != normalize_link_target("https://shikakucheck.com/?a=2")
    assert normalize_link_target("https://shikakucheck.com/") != normalize_link_target("https://blog.shikakucheck.com/")
    assert normalize_link_target("https://shikakucheck.com:8443/") != normalize_link_target("https://shikakucheck.com/")
    assert normalize_link_target("https://shikakucheck.com/path") == normalize_link_target("https://SHIKAKUCHECK.com/path#frag")


def test_link_matches_target_with_approved_canonical_variant():
    target = "https://shikakucheck.com/"
    assert link_matches_target("http://www.shikakucheck.com", target)
    assert link_matches_target("https://shikakucheck.com/qualified", target, variants=("https://shikakucheck.com/qualified",))
    assert not link_matches_target("https://shikakucheck.com/other", target, variants=("https://shikakucheck.com/qualified",))
    assert not link_matches_target("https://evil.example/?u=shikakucheck.com", target)
    assert not link_matches_target("", target)


def test_find_target_link_returns_anchor_rel_and_ignores_unrelated_links():
    html = '<html><body><a href="https://other.example/">Other</a><a href="http://www.shikakucheck.com" rel="nofollow sponsored"> ShikakuCheck </a></body></html>'
    page = extract_html(html, "https://links-example.com/links")
    match = find_target_link(page, "https://shikakucheck.com/")
    assert match is not None
    assert match.href == "http://www.shikakucheck.com"
    assert match.text == "ShikakuCheck"
    assert set(match.rels) == {"nofollow", "sponsored"}
    assert find_target_link(page, "https://shikakucheck.com/other") is None


def test_page_has_noindex_meta_and_x_robots_tag():
    page = extract_html('<html><head><meta name="robots" content="noindex, nofollow"></head><body></body></html>', "https://x.example/")
    assert page_has_noindex(page, {}) is True
    clean = extract_html("<html><head><meta name=\"robots\" content=\"index,follow\"></head></html>", "https://x.example/")
    assert page_has_noindex(clean, {}) is False
    assert page_has_noindex(clean, {"x-robots-tag": "noindex"}) is True
    assert page_has_noindex(clean, {"X-Robots-Tag": "googlebot: none"}) is True
    assert page_has_noindex(clean, {"x-robots-tag": "all"}) is False
    assert _clean_rel(["nofollow", "NOFOLLOW", " sponsored "]) == ["nofollow", "sponsored"]


# ---------------- verification state machine ----------------

def test_verify_backlink_active_noindex_rel_history_and_attribute_change(db, monkeypatch):
    admin = make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    monkeypatch.setattr(settings, "link_missing_alert_threshold", 2)
    backlink = _make_backlink(db)
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)

    page1 = '<html><head><meta name="robots" content="noindex"><link rel="canonical" href="https://links-example.com/links"></head><body><a href="https://www.shikakucheck.com/" rel="nofollow sponsored">ShikakuCheck</a></body></html>'
    outcomes.append(_ok(backlink.referring_page_url, page1))
    out1 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))
    assert out1.status == "success" and out1.link_status == "active"
    assert out1.indexability == "noindex" and out1.notification_event is None
    db.refresh(backlink)
    assert backlink.link_status == "active" and backlink.link_status == "active"
    assert backlink.first_verified_at is not None and backlink.last_http_status == 200
    assert sorted(backlink.rel_values) == ["nofollow", "sponsored"]
    assert backlink.anchor_text == "ShikakuCheck"
    assert backlink.canonical_url == "https://links-example.com/links"
    check1 = db.get(LinkCheck, out1.check_id)
    assert check1.fetch_status == "success" and check1.link_found is True
    assert check1.http_status == 200 and check1.page_noindex is True and check1.robots_allowed is True
    assert check1.response_hash and len(check1.response_hash) == 64
    assert sorted(check1.rel_values) == ["nofollow", "sponsored"]
    assert check1.actual_href == "https://www.shikakucheck.com/"

    # 第二次检查：rel 变化 → 仍 active，但记录属性变化通知
    page2 = '<html><body><a href="https://shikakucheck.com/" rel="ugc">ShikakuCheck</a></body></html>'
    outcomes.append(_ok(backlink.referring_page_url, page2, headers={"content-type": "text/html", "x-robots-tag": "noindex"}))
    later = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    out2 = asyncio.run(verify_backlink(db, settings, backlink.id, now=later))
    assert out2.link_status == "active" and out2.notification_event == "link_attributes_changed"
    assert out2.indexability == "noindex"
    db.refresh(backlink)
    assert backlink.rel_values == ["ugc"]
    notices = db.scalars(select(NotificationLog)).all()
    assert len(notices) == 1 and notices[0].event_type == "link_attributes_changed"
    assert notices[0].channel == "in_app" and notices[0].status == "recorded"
    assert notices[0].payload_summary["backlink_id"] == str(backlink.id)

    # 两次可访问但未找到：第一次 uncertain，第二次才 missing 并告警
    no_link = '<html><body><a href="https://other.example/">other</a></body></html>'
    from datetime import timedelta

    t3 = later + timedelta(minutes=1)
    t4 = later + timedelta(minutes=2)
    t5 = later + timedelta(minutes=3)
    outcomes.append(_ok(backlink.referring_page_url, no_link))
    out3 = asyncio.run(verify_backlink(db, settings, backlink.id, now=t3))
    assert out3.link_status == "uncertain" and out3.notification_event is None
    outcomes.append(_ok(backlink.referring_page_url, no_link))
    out4 = asyncio.run(verify_backlink(db, settings, backlink.id, now=t4))
    assert out4.link_status == "missing" and out4.notification_event == "link_missing"
    # 第三次仍缺失：状态保持，不重复告警
    outcomes.append(_ok(backlink.referring_page_url, no_link))
    out5 = asyncio.run(verify_backlink(db, settings, backlink.id, now=t5))
    assert out5.link_status == "missing" and out5.notification_event is None
    db.refresh(backlink)
    assert backlink.link_status == "missing"
    assert db.scalars(select(LinkCheck).where(LinkCheck.backlink_id == backlink.id)).all().__len__() == 5
    events = [n.event_type for n in db.scalars(select(NotificationLog)).all()]
    assert events.count("link_missing") == 1


def test_verify_backlink_redirected_uncertain_and_inaccessible(db, monkeypatch):
    make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    monkeypatch.setattr(settings, "link_missing_alert_threshold", 2)
    backlink = _make_backlink(db, host="moved-example.com", page="/old")
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)
    url = backlink.referring_page_url

    # 页面跳转：即使最终页有链接，也标 redirected 需人工确认
    outcomes.append(_ok(url, '<html><body><a href="https://shikakucheck.com/">ShikakuCheck</a></body></html>', final_url="https://moved-example.com/new"))
    out = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))
    assert out.link_status == "redirected" and out.notification_event == "link_redirected"
    db.refresh(backlink)
    assert backlink.link_status == "redirected"
    assert "跳转" in db.scalars(select(LinkCheck)).first().error_message

    # 临时 403 / 429 / 超时 / 验证码 / robots 都只能 uncertain，不得判丢失
    cases = [
        (_failure(url, "http_error", "HTTP_403", status_code=403), "blocked", "uncertain"),
        (_failure(url, "http_error", "HTTP_429", status_code=429), "blocked", "uncertain"),
        (_failure(url, "timeout", "FETCH_TIMEOUT"), "timeout", "uncertain"),
        (_failure(url, "captcha", "CAPTCHA_DETECTED"), "blocked", "uncertain"),
        (_failure(url, "robots", "ROBOTS_DISALLOWED"), "blocked", "uncertain"),
    ]
    from datetime import timedelta

    for idx, (outcome, expected_fetch, expected_link) in enumerate(cases):
        outcomes.append(outcome)
        res = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=1 + idx)))
        assert res.link_status == expected_link
        check = db.get(LinkCheck, res.check_id)
        assert check.fetch_status == expected_fetch
    robots_check = db.scalars(select(LinkCheck).order_by(LinkCheck.checked_at.desc(), LinkCheck.id.desc())).first()
    assert robots_check.robots_allowed is False

    # 明确 404：inaccessible（并告警一次）
    outcomes.append(_failure(url, "http_error", "HTTP_404", status_code=404))
    out404 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=10)))
    assert out404.link_status == "inaccessible" and out404.notification_event == "link_inaccessible"
    outcomes.append(_failure(url, "http_error", "HTTP_410", status_code=410))
    out410 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=11)))
    assert out410.link_status == "inaccessible" and out410.notification_event is None

    # 缺失确认计数不会被临时错误打断：回到 500 仍只是 uncertain
    outcomes.append(_failure(url, "http_error", "HTTP_500", status_code=500))
    out500 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=12)))
    assert out500.link_status == "uncertain" and db.get(LinkCheck, out500.check_id).fetch_status == "error"
    # 历史检查全部保留且不可被后续检查覆盖
    checks = db.scalars(select(LinkCheck).where(LinkCheck.backlink_id == backlink.id)).all()
    assert len(checks) == 9
    assert {c.fetch_status for c in checks} == {"success", "blocked", "timeout", "error"}


def test_verify_backlink_threshold_resets_after_active_and_threshold_is_configurable(db, monkeypatch):
    make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    monkeypatch.setattr(settings, "link_missing_alert_threshold", 1)
    backlink = _make_backlink(db, host="threshold-example.com", page="/p")
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)
    url = backlink.referring_page_url
    from datetime import timedelta

    # threshold=1：一次可访问但未找到即缺失
    outcomes.append(_ok(url, "<html><body>nothing</body></html>"))
    out = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))
    assert out.link_status == "missing" and out.notification_event == "link_missing"
    # 恢复 active 后，再缺失会重新告警
    outcomes.append(_ok(url, '<html><body><a href="https://shikakucheck.com/">ok</a></body></html>'))
    out2 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=1)))
    assert out2.link_status == "active"
    outcomes.append(_ok(url, "<html><body>nothing</body></html>"))
    out3 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW + timedelta(minutes=2)))
    assert out3.link_status == "missing" and out3.notification_event == "link_missing"


def test_verify_backlink_not_found_raises_404(db, monkeypatch):
    import uuid
    from app.errors import AppError

    settings = get_settings()
    with pytest.raises(AppError) as exc:
        asyncio.run(verify_backlink(db, settings, uuid.uuid4()))
    assert exc.value.status_code == 404 and exc.value.code == "BACKLINK_NOT_FOUND"


def test_canonical_mismatch_is_independent_risk_and_deduplicated(db, monkeypatch):
    make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    backlink = _make_backlink(db, host="canonical-example.com", page="/links")
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)
    url = backlink.referring_page_url
    html = (
        '<html><head><link rel="canonical" href="https://other-domain.example/different-page"></head>'
        '<body><a href="https://shikakucheck.com/">ok</a></body></html>'
    )
    outcomes.append(_ok(url, html))
    out = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))

    # 跨域 canonical 是独立风险标记，不能因此把仍然存在的外链判为失效/缺失
    assert out.link_status == "active"
    assert out.risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]
    assert out.notification_event == "link_canonical_mismatch"
    assert "link_canonical_mismatch" in out.notification_events
    notices = db.scalars(select(NotificationLog).where(NotificationLog.event_type == "link_canonical_mismatch")).all()
    assert len(notices) == 1
    payload = notices[0].payload_summary
    assert payload["canonical_url"] == "https://other-domain.example/different-page"
    assert payload["risk_flags"] == [CANONICAL_MISMATCH_RISK_FLAG]
    assert payload["referring_page_url"] == url

    from app.routers.backlinks import _serialize

    db.refresh(backlink)
    assert _serialize(backlink).risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]

    # 相同 canonical 重复检查不重复通知
    outcomes.append(_ok(url, html))
    out2 = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW.replace(minute=1)))
    assert out2.link_status == "active"
    assert out2.risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]
    assert out2.notification_event is None
    assert len(db.scalars(select(NotificationLog).where(NotificationLog.event_type == "link_canonical_mismatch")).all()) == 1


def test_canonical_mismatch_uses_final_url_after_redirect(db, monkeypatch):
    make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    backlink = _make_backlink(db, host="redirect-canonical.com", page="/old")
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)
    final_url = "https://redirect-canonical.com/new"

    # 重定向后的相对 canonical 按最终 URL 解析，与最终 URL 一致时不应误报风险
    outcomes.append(
        _ok(
            backlink.referring_page_url,
            '<html><head><link rel="canonical" href="/new"></head>'
            '<body><a href="https://shikakucheck.com/">ok</a></body></html>',
            final_url=final_url,
        )
    )
    out = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))
    assert out.link_status == "redirected"
    assert out.risk_flags == []
    assert out.notification_event == "link_redirected"
    assert "link_canonical_mismatch" not in out.notification_events
    assert db.scalars(select(NotificationLog).where(NotificationLog.event_type == "link_canonical_mismatch")).all() == []

    db.refresh(backlink)
    from app.routers.backlinks import _serialize, get_backlink

    assert _serialize(backlink, final_url=final_url).risk_flags == []
    assert get_backlink(backlink.id, db=db, auth=None).risk_flags == []

    # 后续失败检查不能覆盖最近一次成功检查的最终 URL，风险标记仍应为空
    outcomes.append(_failure(backlink.referring_page_url, "http_error", "HTTP_500", status_code=500))
    failed = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW.replace(minute=1)))
    assert failed.risk_flags == []
    assert get_backlink(backlink.id, db=db, auth=None).risk_flags == []

    # 最终 URL 与 canonical 不一致（canonical 指向来源 /old）时必须报风险
    backlink2 = _make_backlink(db, host="redirect-canonical-mismatch.com", page="/old")
    outcomes.append(
        _ok(
            backlink2.referring_page_url,
            '<html><head><link rel="canonical" href="/old"></head>'
            '<body><a href="https://shikakucheck.com/">ok</a></body></html>',
            final_url="https://redirect-canonical-mismatch.com/new",
        )
    )
    out2 = asyncio.run(verify_backlink(db, settings, backlink2.id, now=NOW))
    assert out2.link_status == "redirected"
    assert out2.risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]
    assert "link_canonical_mismatch" in out2.notification_events
    db.refresh(backlink2)
    assert get_backlink(backlink2.id, db=db, auth=None).risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]


def test_canonical_to_missing_page_is_risk_only_and_matching_canonical_is_clean(db, monkeypatch):
    make_user(db, email="admin@example.com", role="admin")
    settings = get_settings()
    backlink = _make_backlink(db, host="canonical-missing.com", page="/links")
    outcomes: list[PageFetchOutcome] = []

    async def fake_fetch(_db, _settings, url, **kwargs):
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", fake_fetch)
    url = backlink.referring_page_url
    # canonical 指向一个并不存在的路径（不会被本服务抓取），页面自身仍可访问且含外链
    outcomes.append(
        _ok(
            url,
            '<html><head><link rel="canonical" href="https://canonical-missing.com/does-not-exist"></head>'
            '<body><a href="https://shikakucheck.com/">ok</a></body></html>',
        )
    )
    out = asyncio.run(verify_backlink(db, settings, backlink.id, now=NOW))
    assert out.link_status == "active"
    assert out.risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]
    assert len(db.scalars(select(LinkCheck)).all()) == 1

    # 只有真正不同的 canonical 才报告风险；scheme/www/尾斜杠差异按 URL 规范化视为一致
    assert not is_canonical_mismatch("https://www.example.com/links/", "http://example.com/links")
    assert not is_canonical_mismatch("https://example.com/links", "https://example.com/links/")

    backlink2 = _make_backlink(db, host="canonical-clean.com", page="/links")
    outcomes.append(
        _ok(
            backlink2.referring_page_url,
            '<html><head><link rel="canonical" href="https://canonical-clean.com/links"></head>'
            '<body><a href="https://shikakucheck.com/">ok</a></body></html>',
        )
    )
    clean = asyncio.run(verify_backlink(db, settings, backlink2.id, now=NOW))
    assert clean.link_status == "active"
    assert clean.risk_flags == []

    # canonical 指向内网地址时只产生独立风险标记，服务不得主动抓取 canonical
    fetch_calls: list[str] = []

    async def counting_fetch(_db, _settings, url, **kwargs):
        fetch_calls.append(url)
        return outcomes.pop(0)

    monkeypatch.setattr("app.verification.service.fetch_page", counting_fetch)
    backlink3 = _make_backlink(db, host="canonical-intranet.com", page="/links")
    outcomes.append(
        _ok(
            backlink3.referring_page_url,
            '<html><head><link rel="canonical" href="http://127.0.0.1:8080/private">'
            '</head><body><a href="https://shikakucheck.com/">ok</a></body></html>',
        )
    )
    intranet = asyncio.run(verify_backlink(db, settings, backlink3.id, now=NOW))
    assert intranet.link_status == "active"
    assert intranet.risk_flags == [CANONICAL_MISMATCH_RISK_FLAG]
    assert fetch_calls == [backlink3.referring_page_url]
