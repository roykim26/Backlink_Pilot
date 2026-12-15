from __future__ import annotations

import json

PROMPT_VERSION = "eval-v1"

SCORE_FIELDS = (
    "relevance_score",
    "content_quality_score",
    "site_legitimacy_score",
    "technical_quality_score",
    "link_environment_score",
    "submission_value_score",
    "total_score",
)
FREE_VALUES = {"free", "paid", "unknown"}
EXCHANGE_VALUES = {"no_exchange", "exchange_required", "unknown"}
AUTOMATION_VALUES = {"allowed", "prohibited", "unknown", "manual_only"}
DECISION_VALUES = {
    "needs_review",
    "reject",
    "approve",
    "approved",
    "recommend_approve",
    "recommend_review",
    "recommend_reject",
    "suggest_reject",
}

SYSTEM_PROMPT = (
    "You are a conservative backlink opportunity analyst for a Japanese exam-preparation / study-abroad site (ShikakuCheck). "
    "Your output is advisory only: a human always makes the final approval and submission decision. "
    "Hard business rules: only free backlinks are acceptable; no paid listings/sponsorships/memberships/purchased links; "
    "no link exchanges or reciprocal links; no spam, gambling, adult, scam or link-selling sites; "
    "never fabricate facts, traffic numbers, reviews or relationships. "
    "When the page does not clearly prove a property (free, no exchange, automation policy, quality), return 'unknown' and decision 'needs_review'. "
    "Never mark decision as approved/approve; if you believe a page should be rejected or blocked, return decision 'needs_review' or 'reject' as a suggestion only. "
    "Scores must be 0-100 integers. Respond with a single JSON object only, no markdown fences. "
    "Required JSON fields: relevance_score, content_quality_score, site_legitimacy_score, technical_quality_score, "
    "link_environment_score, submission_value_score, total_score, free_status, exchange_status, automation_policy, "
    "risk_flags (array of uppercase strings), hard_block (boolean), decision, "
    "evidence (array of {claim, source_url, confidence}), reasoning_summary (string), confidence (0-1 number)."
)


def build_input(opportunity, page, rule_context: dict, *, max_chars: int = 24000) -> dict:
    storage = page.to_storage() if hasattr(page, "to_storage") else {}
    excerpt = storage.get("text_excerpt", "")
    overhead = 4000
    budget = max(1000, max_chars - overhead)
    return {
        "opportunity_id": str(getattr(opportunity, "id", "")),
        "url": getattr(opportunity, "normalized_url", "") or getattr(opportunity, "source_url", ""),
        "domain": rule_context.get("domain", ""),
        "source_url": getattr(opportunity, "source_url", ""),
        "discovery_source": getattr(opportunity, "discovery_source", None),
        "discovery_query": getattr(opportunity, "discovery_query", None),
        "category": getattr(opportunity, "category", None),
        "opportunity_type": getattr(opportunity, "opportunity_type", None),
        "language": storage.get("language") or getattr(opportunity, "language", None),
        "title": storage.get("title", "") or getattr(opportunity, "page_title", "") or "",
        "description": storage.get("description", "") or getattr(opportunity, "page_description", "") or "",
        "headings": storage.get("headings", []),
        "meta_robots": storage.get("meta_robots", ""),
        "canonical_url": storage.get("canonical_url"),
        "text_excerpt": excerpt[:budget],
        "text_length": storage.get("text_length", 0),
        "external_links_count": storage.get("external_links_count", 0),
        "nofollow_external_count": storage.get("nofollow_external_count", 0),
        "form_count": storage.get("form_count", 0),
        "has_contact_link": storage.get("has_contact_link", False),
        "has_about_link": storage.get("has_about_link", False),
        "has_privacy_link": storage.get("has_privacy_link", False),
        "external_links_sample": storage.get("external_links_sample", [])[:30],
        "rule_engine": {
            "hard_block": rule_context.get("hard_block", False),
            "hard_block_reason": rule_context.get("hard_block_reason"),
            "free_status": rule_context.get("free_status", "unknown"),
            "exchange_status": rule_context.get("exchange_status", "unknown"),
            "automation_policy": rule_context.get("automation_policy", "unknown"),
            "risk_flags": rule_context.get("risk_flags", []),
            "rule_total": rule_context.get("rule_total"),
            "rule_dimensions": rule_context.get("rule_dimensions", {}),
        },
        "schema_version": PROMPT_VERSION,
    }


def render_user_prompt(input_payload: dict) -> str:
    return (
        "请按系统要求评估以下外链机会，只输出合法 JSON：\n"
        + json.dumps(input_payload, ensure_ascii=False, indent=2)
    )


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_ai_output(payload) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return None, ["输出不是 JSON 对象"]
    cleaned: dict = {}
    for field in SCORE_FIELDS:
        value = payload.get(field)
        if not _is_number(value):
            errors.append(f"{field} 缺失或不是数字")
            continue
        if value < 0 or value > 100:
            errors.append(f"{field} 超出 0-100")
            continue
        cleaned[field] = round(float(value), 2)
    for field, allowed in (("free_status", FREE_VALUES), ("exchange_status", EXCHANGE_VALUES), ("automation_policy", AUTOMATION_VALUES)):
        value = payload.get(field)
        if value not in allowed:
            errors.append(f"{field} 非法：{value!r}")
        else:
            cleaned[field] = value
    decision = payload.get("decision")
    if decision not in DECISION_VALUES:
        errors.append(f"decision 非法：{decision!r}")
    else:
        cleaned["decision"] = decision
    risk_flags = payload.get("risk_flags")
    if not isinstance(risk_flags, list) or not all(isinstance(item, str) for item in risk_flags):
        errors.append("risk_flags 必须是字符串数组")
    else:
        cleaned["risk_flags"] = [item[:80] for item in risk_flags][:30]
    hard_block = payload.get("hard_block")
    if not isinstance(hard_block, bool):
        errors.append("hard_block 必须是布尔值")
    else:
        cleaned["hard_block"] = hard_block
    evidence = payload.get("evidence")
    if not isinstance(evidence, list):
        errors.append("evidence 必须是数组")
    else:
        cleaned_evidence = []
        for item in evidence[:20]:
            if not isinstance(item, dict):
                errors.append("evidence 元素必须是对象")
                continue
            claim = item.get("claim")
            source_url = item.get("source_url")
            conf = item.get("confidence", 0.5)
            if not isinstance(claim, str) or not isinstance(source_url, str) or not _is_number(conf) or not 0 <= conf <= 1:
                errors.append("evidence 元素字段不合法")
                continue
            cleaned_evidence.append({"claim": claim[:500], "source_url": source_url[:1000], "confidence": round(float(conf), 3)})
        cleaned["evidence"] = cleaned_evidence
    reasoning = payload.get("reasoning_summary")
    if not isinstance(reasoning, str):
        errors.append("reasoning_summary 必须是字符串")
    else:
        cleaned["reasoning_summary"] = reasoning[:2000]
    if "confidence" in payload:
        conf = payload.get("confidence")
        if not _is_number(conf) or not 0 <= conf <= 1:
            errors.append("confidence 必须在 0-1 之间")
        else:
            cleaned["confidence"] = round(float(conf), 3)
    if errors:
        return None, errors
    return cleaned, []