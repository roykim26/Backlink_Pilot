from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.risk_engine.rules import RiskResult

INFERENCE_VERSION = "policy-auto-v1"

ACTIONABLE_TYPES = {"resource_page", "directory", "editorial", "community"}
PUBLIC_HOST_SUFFIXES = (".ac.jp", ".go.jp", ".lg.jp", ".edu", ".gov", ".gov.uk", ".ac.uk", ".edu.au", ".or.jp", ".int")

PAID_SIGNAL_RE = re.compile(
    r"(有料掲載|有料登録|有料会員|掲載料|掲載費用|月額|年額|会費|入会金|決済|クレジットカード|銀行振込|"
    r"paid (?:link|listing|submission|placement)|listing fee|fee required|membership required|"
    r"subscription required|paypal|stripe|buy (?:a )?link|link selling|料金プラン|有料プラン)",
    re.IGNORECASE,
)
COMMUNITY_RE = re.compile(r"(forum|bulletin board|\bbbs\b|掲示板|コミュニティ|community|\bqa\b|stack exchange|reddit|5ch|質問板)", re.IGNORECASE)
PRODUCT_RE = re.compile(r"(ランキング|比較サイト|おすすめ商品|product listing|price comparison|料金比較|best .* tools|レビュー一覧)", re.IGNORECASE)
DIRECTORY_RE = re.compile(r"(web directory|directory|ディレクトリ|サイト登録|登録サイト|url登録|リンク登録|add (?:your )?(?:url|site|link)|submit (?:a )?(?:site|url|link)|カテゴリ一覧|ポータルサイト)", re.IGNORECASE)
RESOURCE_RE = re.compile(r"(リンク集|リンクページ|関連リンク|お役立ちリンク|参考リンク|リンク一覧|url集|links? page|useful links|resource links|リンクス|まとめ.*リンク)", re.IGNORECASE)
EDITORIAL_RE = re.compile(r"(ブログ|blog|コラム|column|記事|article|エッセイ|寄稿|editorial|magazine|ニュース|news)", re.IGNORECASE)
FORM_LINK_RE = re.compile(r"(entry|apply|application|form|submit|register|contact-form|inquiry-form|応募|申込|登録フォーム)", re.IGNORECASE)


@dataclass
class PolicyAssessment:
    opportunity_type: str = "other"
    submission_method: str = "manual"
    free_status: str = "unknown"
    exchange_status: str = "unknown"
    automation_policy: str = "manual_only"
    uncertainties: list[str] = field(default_factory=list)
    items: dict[str, dict] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": INFERENCE_VERSION,
            "decision": "partially_inferred" if self.uncertainties else "auto_inferred",
            "items": self.items,
            "uncertainties": self.uncertainties,
            "notes": self.notes,
        }


def _norm(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _is_public_host(host: str) -> bool:
    h = (host or "").lower().split(":")[0]
    if not h:
        return False
    return any(h == suffix.lstrip(".") or h.endswith(suffix) for suffix in PUBLIC_HOST_SUFFIXES)


def _explicit_matches(risk: RiskResult, rules: set[str]) -> list[str]:
    hits: list[str] = []
    for event in risk.evidence or []:
        if event.get("source") != "rule" or event.get("rule") not in rules:
            continue
        for match in event.get("matches") or []:
            text = _norm(match)
            if text and text not in hits:
                hits.append(text)
    return hits


def _item(value: str, status: str, confidence: str, basis: str, source: str) -> dict:
    return {"value": value, "status": status, "confidence": confidence, "basis": basis, "source": source}


def _infer_type(opportunity, page, host: str) -> tuple[str, str]:
    url = str(getattr(opportunity, "normalized_url", "") or "")
    title = str(getattr(page, "title", "") or getattr(opportunity, "page_title", "") or "")
    description = str(getattr(page, "description", "") or getattr(opportunity, "page_description", "") or "")
    headings = getattr(page, "headings", None) or []
    text = str(getattr(page, "text", "") or "")
    heading_text = " ".join(str(h) for h in headings[:10])
    scope = _norm(f"{url} {title} {description} {heading_text}")[:4000]
    corpus = scope + " " + _norm(text)[:8000]
    ext_fn = getattr(page, "external_links", None)
    ext_count = 0
    if callable(ext_fn):
        try:
            ext_count = len(ext_fn())
        except Exception:  # noqa: BLE001
            ext_count = 0
    else:
        ext_count = int(getattr(page, "external_links_count", 0) or 0)
    path = urlsplit(url).path.lower() if url else ""
    linkish_path = any(k in path for k in ("/link", "/links", "/directory", "/resource", "/resources", "/bookmark", "/webdir"))

    match = COMMUNITY_RE.search(scope) or COMMUNITY_RE.search(corpus[:2000])
    if match:
        return "community", f"页面标题/内容匹配社区特征（{match.group(0)}）"
    match = DIRECTORY_RE.search(scope)
    if match or (DIRECTORY_RE.search(corpus) and ext_count >= 5):
        matched = match or DIRECTORY_RE.search(corpus)
        return "directory", f"页面标题/内容匹配目录站特征（{matched.group(0) if matched else 'directory'}；外链数 {ext_count}）"
    match = RESOURCE_RE.search(corpus)
    if match or (linkish_path and ext_count >= 15) or (ext_count >= 30 and any(k in corpus for k in ("リンク", "links", "カテゴリ", "category"))):
        if match:
            return "resource_page", f"页面标题/内容匹配资源页特征（{match.group(0)}；外链数 {ext_count}）"
        return "resource_page", f"页面路径与大量外链结构符合资源链接页（外链数 {ext_count}）"
    match = PRODUCT_RE.search(scope)
    if match:
        return "product_listing", f"页面标题匹配产品/列表特征（{match.group(0)}）"
    match = EDITORIAL_RE.search(scope)
    if match and ext_count < 15:
        return "editorial", f"页面标题匹配文章/编辑内容特征（{match.group(0)}）"
    return "other", f"未匹配资源页/目录站/社区/编辑内容特征（外链数 {ext_count}）"


def _infer_submission_method(page, risk: RiskResult) -> tuple[str, str, str, str]:
    forms = list(getattr(page, "forms", None) or [])
    submission_forms = [f for f in forms if getattr(f, "is_submission", False)]
    if submission_forms:
        form = submission_forms[0]
        fields = ", ".join(form.input_names[:6]) or "无命名字段"
        return "form", "page_structure", "high", f"页面存在可提交表单（action={form.action[:120]}；字段={fields}）"
    emails = [str(e) for e in (getattr(page, "mailto_emails", None) or [])]
    if emails:
        return "email", "page_structure", "high", f"页面提供联系邮箱：{', '.join(emails[:3])}"
    if risk.automation_policy == "allowed":
        return "api", "page_text", "high", "页面声明允许 API 提交，需人工确认接口细节（V1.0 不执行自动提交）"
    links = [str(u) for u in (getattr(page, "submission_links", None) or [])]
    form_links = [u for u in links if FORM_LINK_RE.search(u)]
    if form_links:
        return "form", "page_structure", "medium", f"页面提供表单/申请入口链接：{form_links[0][:160]}"
    if links:
        return "editorial", "page_structure", "medium", f"页面提供联系/投稿入口（需人工打开并按站点说明提交）：{links[0][:160]}"
    return "manual", "missing_signal", "low", "页面未发现表单、邮箱或投稿入口，需要人工查找投稿方式"


def infer_policy(opportunity, page, *, host: str, risk: RiskResult) -> PolicyAssessment:
    """Infer policy metadata from page structure and content, with traceable evidence.

    Hard blocks are never overridden: callers must only use this for non-blocked pages.
    Explicit page statements always win over inference."""
    assessment = PolicyAssessment()
    if risk.hard_block:
        assessment.free_status = risk.free_status
        assessment.exchange_status = risk.exchange_status
        assessment.automation_policy = risk.automation_policy
        assessment.notes.append("硬性规则命中，不进行自动状态推断")
        return assessment

    title = str(getattr(page, "title", "") or getattr(opportunity, "page_title", "") or "")
    description = str(getattr(page, "description", "") or getattr(opportunity, "page_description", "") or "")
    headings = getattr(page, "headings", None) or []
    text = str(getattr(page, "text", "") or "")
    corpus = _norm(" ".join([title, description, " ".join(str(h) for h in headings[:10]), text[:6000]]))
    public_host = _is_public_host(host)

    opp_type, type_basis = _infer_type(opportunity, page, host)
    assessment.opportunity_type = opp_type
    assessment.items["opportunity_type"] = _item(opp_type, "inferred", "medium", type_basis, "page_structure")

    method, method_source, method_conf, method_basis = _infer_submission_method(page, risk)
    assessment.submission_method = method
    assessment.items["submission_method"] = _item(method, "inferred", method_conf, method_basis, method_source)

    # free_status
    free_hits = _explicit_matches(risk, {"FREE_SUBMISSION"})
    if risk.free_status == "free":
        assessment.free_status = "free"
        assessment.items["free_status"] = _item(
            "free", "explicit", "high",
            f"页面文本显式命中免费表述：{'、'.join(free_hits[:3])}" if free_hits else "规则识别为免费",
            "page_text",
        )
    elif opp_type in ACTIONABLE_TYPES or public_host:
        paid_hit = PAID_SIGNAL_RE.search(corpus)
        if paid_hit:
            assessment.free_status = "unknown"
            assessment.uncertainties.append("free_status")
            assessment.items["free_status"] = _item(
                "unknown", "unknown", "low",
                f"页面出现可能的收费/会员信号（{paid_hit.group(0)}），自动推断不可靠，需人工确认",
                "page_text",
            )
        else:
            assessment.free_status = "free"
            host_note = "公共机构/非营利域名" if public_host else f"页面类型为 {opp_type}"
            assessment.items["free_status"] = _item(
                "free", "inferred", "medium",
                f"页面未出现有料/会費/決済等收费投稿表述；结合{host_note}与公开资源内容，推断为免费公开资源（自动推断，非页面明示）",
                "page_structure",
            )
    else:
        assessment.free_status = "unknown"
        assessment.uncertainties.append("free_status")
        assessment.items["free_status"] = _item(
            "unknown", "unknown", "low",
            "页面类型为其他且未发现免费/收费明确表述，未达到自动推断条件，需人工确认",
            "missing_signal",
        )

    # exchange_status
    exchange_hits = _explicit_matches(risk, {"NO_EXCHANGE_REQUIRED"})
    if risk.exchange_status == "no_exchange":
        assessment.exchange_status = "no_exchange"
        assessment.items["exchange_status"] = _item(
            "no_exchange", "explicit", "high",
            f"页面文本显式命中无需互链表述：{'、'.join(exchange_hits[:3])}" if exchange_hits else "规则识别为无需互链",
            "page_text",
        )
    elif opp_type in ACTIONABLE_TYPES or public_host:
        assessment.exchange_status = "no_exchange"
        assessment.items["exchange_status"] = _item(
            "no_exchange", "inferred", "medium",
            "页面未发现相互リンク/リンク交換/返礼等互链要求，按单向公开链接处理（自动推断，非页面明示）",
            "page_structure",
        )
    else:
        assessment.exchange_status = "unknown"
        assessment.uncertainties.append("exchange_status")
        assessment.items["exchange_status"] = _item(
            "unknown", "unknown", "low",
            "页面类型为其他且未发现互链政策表述，未达到自动推断条件，需人工确认",
            "missing_signal",
        )

    # automation_policy: V1.0 never auto-submits; absent explicit API, treat as manual_only
    automation_rules = {"AUTOMATION_ALLOWED", "AUTOMATION_PROHIBITED", "MANUAL_SUBMISSION_ONLY"}
    automation_hits = _explicit_matches(risk, automation_rules)
    if risk.automation_policy in {"allowed", "manual_only", "prohibited"}:
        assessment.automation_policy = risk.automation_policy
        assessment.items["automation_policy"] = _item(
            risk.automation_policy, "explicit", "high",
            f"页面文本显式命中自动化政策表述：{'、'.join(automation_hits[:3])}" if automation_hits else "规则识别到自动化政策表述",
            "page_text",
        )
    else:
        assessment.automation_policy = "manual_only"
        assessment.items["automation_policy"] = _item(
            "manual_only", "policy_default", "high",
            "V1.0 不执行自动注册、自动发邮件或自动提交；页面未提供可自动调用的公开 API 提交方式，按仅人工提交处理",
            "policy_default",
        )

    assessment.notes = [
        "自动推断仅用于减少人工初筛，不代表站点正式授权；所有外部提交仍必须人工确认。",
        "命中付费/互链/垃圾站等硬性规则时直接拒绝，自动推断不会覆盖硬性规则。",
    ]
    if method == "manual":
        assessment.notes.append("未发现明确投稿入口，建议人工查看网站页脚、关于页面或站点导航。")
    return assessment
