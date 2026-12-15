from __future__ import annotations

import re
from dataclasses import dataclass

SCORE_WEIGHTS = {
    "relevance": 25,
    "content_quality": 20,
    "site_legitimacy": 15,
    "technical_quality": 15,
    "link_environment": 15,
    "submission_value": 10,
}

SCORE_BANDS = (
    (85, "high_priority_human_review", "高优先级，等待人工审核批准"),
    (70, "normal_human_review", "普通优先级，等待人工审核批准"),
    (50, "needs_more_research", "需要补充调查后再决定"),
    (0, "suggest_reject", "建议拒绝（仍需人工确认）"),
)


@dataclass
class RuleScore:
    total: float
    dimensions: dict[str, float]
    notes: list[str]


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value)))


def band_for_score(score: float) -> tuple[str, str]:
    for threshold, band, label in SCORE_BANDS:
        if score >= threshold:
            return band, label
    return SCORE_BANDS[-1][1], SCORE_BANDS[-1][2]


def weighted_total(dimensions: dict[str, float]) -> float:
    total = 0.0
    for key, weight in SCORE_WEIGHTS.items():
        total += clamp(dimensions.get(key, 0.0)) * weight / 100.0
    return round(clamp(total), 2)


def _tokens(query: str | None) -> list[str]:
    if not query:
        return []
    lowered = query.lower()
    raw = re.split(r"[\s,،/|]+", lowered)
    tokens = [tok for tok in raw if len(tok) >= 2]
    if not tokens and lowered.strip():
        tokens = [lowered.strip()]
    return tokens


def _query_match_ratio(query: str | None, haystack: str) -> float:
    tokens = _tokens(query)
    if not tokens:
        return 0.0
    lowered = (haystack or "").lower()
    compact = re.sub(r"\s+", "", lowered)
    hits = 0
    for token in tokens:
        if token in lowered or re.sub(r"\s+", "", token) in compact:
            hits += 1
    return hits / len(tokens)


def score_rules(opportunity, page, *, free_status: str, exchange_status: str, automation_policy: str, hard_block: bool, whitelisted: bool, risk_flags: list[str]) -> RuleScore:
    title = getattr(page, "title", "") or getattr(opportunity, "page_title", "") or ""
    description = getattr(page, "description", "") or getattr(opportunity, "page_description", "") or ""
    text = page.text_excerpt() if hasattr(page, "text_excerpt") else (getattr(page, "text", "") or "")[:6000]
    headings = " ".join(getattr(page, "headings", []) or [])
    url = getattr(opportunity, "normalized_url", "") or ""
    query = getattr(opportunity, "discovery_query", None) or ""
    category = getattr(opportunity, "category", None) or ""
    language = getattr(page, "language", None) or getattr(opportunity, "language", None) or ""
    notes: list[str] = []

    # 1. relevance
    strong = " ".join([title, description, headings, url])
    weak = " ".join([text, category])
    ratio_strong = _query_match_ratio(query, strong)
    ratio_weak = _query_match_ratio(query, weak)
    relevance = 35.0
    if query:
        relevance += ratio_strong * 40.0
        relevance += max(0.0, ratio_weak - ratio_strong * 0.5) * 15.0
        if language and any(ord(ch) > 0x3000 for ch in query or "") and language == "ja":
            relevance += 5.0
    else:
        relevance += 5.0
    if category and category.lower() in strong.lower():
        relevance += 5.0
    relevance = clamp(relevance)

    # 2. content_quality
    text_len = len(text)
    content = 25.0
    content += min(30.0, text_len / 40.0)
    if len(title) >= 10:
        content += 10.0
    if len(description) >= 40:
        content += 10.0
    if len(getattr(page, "headings", []) or []) >= 2:
        content += 10.0
    external_count = len(page.external_links()) if hasattr(page, "external_links") else 0
    link_count = len(getattr(page, "links", []) or [])
    if text_len < 300 and link_count > 30:
        content -= 15.0
        notes.append("正文过短而链接过多，疑似链接列表页")
    if text_len > 3000:
        content += 10.0
    content = clamp(content)

    # 3. site_legitimacy
    legitimacy = 30.0
    if url.lower().startswith("https://"):
        legitimacy += 10.0
    if getattr(page, "has_about_link", False):
        legitimacy += 12.0
    if getattr(page, "has_contact_link", False):
        legitimacy += 12.0
    if getattr(page, "has_privacy_link", False):
        legitimacy += 10.0
    if text_len >= 800:
        legitimacy += 6.0
    if whitelisted:
        legitimacy += 10.0
    if any(flag in risk_flags for flag in ("SPAM_CONTENT", "MALWARE_OR_SCAM", "BLACKLISTED")):
        legitimacy = 0.0
    if external_count > 120 and text_len < 800:
        legitimacy -= 20.0
        notes.append("外链数量异常偏高")
    legitimacy = clamp(legitimacy)

    # 4. technical_quality
    technical = 35.0
    if url.lower().startswith("https://"):
        technical += 15.0
    if getattr(page, "language", None):
        technical += 10.0
    if len(description) >= 40:
        technical += 10.0
    if getattr(page, "canonical_url", None):
        technical += 5.0
    meta_robots = (getattr(page, "meta_robots", "") or "").lower()
    if "noindex" in meta_robots or "nofollow" in meta_robots:
        technical -= 25.0
        notes.append("页面 meta robots 含 noindex/nofollow")
    if text_len >= 500:
        technical += 10.0
    technical = clamp(technical)

    # 5. link_environment
    link_environment = 70.0
    if external_count == 0:
        link_environment = 55.0
    elif external_count <= 20:
        link_environment = 85.0
    elif external_count <= 50:
        link_environment = 75.0
    elif external_count <= 100:
        link_environment = 55.0
    else:
        link_environment = 30.0
    nofollow_external = page.nofollow_external_count() if hasattr(page, "nofollow_external_count") else 0
    if external_count and nofollow_external / external_count >= 0.6:
        link_environment -= 10.0
        notes.append("外部链接多为 nofollow")
    if any(flag in risk_flags for flag in ("PAID_LINK_REQUIRED", "LINK_EXCHANGE_REQUIRED", "LINK_SELLING")):
        link_environment = 0.0
    link_environment = clamp(link_environment)

    # 6. submission_value
    opportunity_type = getattr(opportunity, "opportunity_type", None) or "other"
    type_base = {
        "directory": 75.0,
        "resource_page": 80.0,
        "editorial": 70.0,
        "product_listing": 65.0,
        "community": 50.0,
        "other": 45.0,
    }.get(opportunity_type, 45.0)
    submission = type_base
    if getattr(page, "form_count", 0) > 0:
        submission += 5.0
    if getattr(page, "has_contact_link", False):
        submission += 5.0
    if free_status == "free":
        submission += 10.0
    elif free_status == "paid":
        submission = 0.0
    if exchange_status == "no_exchange":
        submission += 5.0
    elif exchange_status == "exchange_required":
        submission = 0.0
    if automation_policy == "prohibited":
        submission -= 10.0
    if hard_block:
        submission = 0.0
    submission = clamp(submission)

    dimensions = {
        "relevance": round(relevance, 2),
        "content_quality": round(content, 2),
        "site_legitimacy": round(legitimacy, 2),
        "technical_quality": round(technical, 2),
        "link_environment": round(link_environment, 2),
        "submission_value": round(submission, 2),
    }
    total = 0.0 if hard_block else weighted_total(dimensions)
    return RuleScore(total=total, dimensions=dimensions, notes=notes)