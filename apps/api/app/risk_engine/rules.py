from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

BLACKLIST_REASON_CODES = {
    "PAID_LINK_REQUIRED",
    "LINK_EXCHANGE_REQUIRED",
    "SPAM_CONTENT",
    "MALWARE_OR_SCAM",
    "LINK_SELLING",
    "AUTOMATION_PROHIBITED",
    "IRRELEVANT_LOW_VALUE",
    "MANUAL_BLOCK",
}

PAID_PATTERNS = (
    r"paid\s+(guest\s+)?post",
    r"paid\s+link",
    r"link\s+insertion\s+fee",
    r"link\s+placement\s+fee",
    r"paid\s+submission",
    r"paid\s+directory",
    r"listing\s+fee",
    r"submission\s+fee",
    r"sponsor(?:ed)?\s+(?:post|article|listing|link)",
    r"pay\s+(?:for|to\s+get)\s+(?:a\s+)?(?:link|listing|submission|placement)",
    r"premium\s+listing\s+(?:fee|only)",
    r"membership\s+required\s+to\s+submit",
    r"become\s+a\s+(?:paid\s+)?member\s+to\s+submit",
    r"有料掲載",
    r"掲載料",
    r"寄稿料",
    r"有料[^。\n]{0,12}(?:掲載|登録|リンク|投稿)",
    r"月額[^。\n]{0,12}(?:掲載|リンク|会員|プラン)",
    r"年会費[^。\n]{0,12}(?:掲載|登録)",
    r"スポンサー(?:枠|記事|リンク)",
    r"リンク[^。\n]{0,8}有料",
)
LINK_EXCHANGE_PATTERNS = (
    r"link\s+exchange",
    r"reciprocal\s+link",
    r"links?\s+back\s+to\s+us",
    r"link\s+back\s+to\s+our\s+site",
    r"we\s+only\s+accept\s+links\s+that",
    r"add\s+our\s+(?:site|link|banner)",
    r"相互リンク",
    r"リンク交換",
    r"リンクを貼って",
    r"当サイトへのリンク",
    r"リンク返し",
)
LINK_SELLING_PATTERNS = (
    r"sell\s+links",
    r"links\s+for\s+sale",
    r"buy\s+(?:back)?links",
    r"link\s+selling",
    r"selling\s+links",
    r"paid\s+links\s+(?:for\s+sale|available)",
    r"リンクを?販売",
    r"リンク売買",
    r"有料リンク販売",
)
SPAM_PATTERNS = (
    r"\bcasino\b",
    r"\bgambling\b",
    r"\bsports\s+betting\b",
    r"\bporn\b",
    r"\bxxx\b",
    r"\badult\s+video",
    r"\bpayday\s+loan",
    r"カジノ",
    r"ギャンブル",
    r"出会い系",
    r"アダルト",
    r"風俗",
    r"闇金",
)
SCAM_PATTERNS = (
    r"\bmalware\b",
    r"\bphishing\b",
    r"\bscam\b",
    r"\bhacked\s+by\b",
    r"フィッシング詐欺",
    r"マルウェア",
    r"詐欺サイト",
    r"ウイルス感染",
)
AUTOMATION_PROHIBITED_PATTERNS = (
    r"automated\s+(?:submissions?|requests?|access)\s+(?:are|is)\s+(?:strictly\s+)?(?:prohibited|forbidden|not\s+allowed|banned)",
    r"no\s+automated\s+(?:submissions?|requests?|access)",
    r"do\s+not\s+submit\s+automatically",
    r"bots?\s+(?:are\s+)?(?:not\s+allowed|prohibited|forbidden)",
    r"no\s+bots",
    r"自動投稿は禁止",
    r"自動登録は禁止",
    r"ボットによる(?:投稿|登録|アクセス)は禁止",
    r"自動での(?:投稿|登録|送信)は禁止",
    r"自動送信は禁止",
)
MANUAL_ONLY_PATTERNS = (
    r"manual\s+submission\s+only",
    r"manually\s+submit",
    r"submission\s+must\s+be\s+manual",
    r"手動(?:での)?(?:投稿|登録|申請)のみ",
    r"手動で(?:投稿|登録|申請)",
)
AUTOMATION_ALLOWED_PATTERNS = (
    r"automated\s+(?:submissions?|listing)\s+(?:are|is)\s+allowed",
    r"api\s+available\s+for\s+submissions",
    r"自動投稿可",
    r"自動登録可",
    r"API(?:での)?(?:投稿|登録)可能",
)
LOW_VALUE_PATTERNS = (
    r"link\s+farm",
    r"free\s+backlinks?",
    r"backlink\s+generator",
    r"seo\s+link\s+list",
    r"auto\s+approve(?:d)?\s+links",
    r"無料被リンク",
    r"被リンク獲得",
    r"自動承認.*リンク",
    r"相互リンク集",
)
FREE_PATTERNS = (
    r"free\s+(?:submission|listing|directory|listing\s+site)",
    r"submit\s+(?:your\s+site\s+)?for\s+free",
    r"no\s+(?:fee|cost|charge)",
    r"無料掲載",
    r"無料登録",
    r"無料で(?:登録|掲載|投稿)",
    r"掲載無料",
)
NO_EXCHANGE_PATTERNS = (
    r"no\s+(?:link\s+)?back\s*(?:link)?\s+required",
    r"no\s+reciprocal\s+link",
    r"one[- ]way\s+link",
    r"相互リンク不要",
    r"リンク返し不要",
    r"リンクの貼り返しは不要",
    r"一方通行",
)


@dataclass
class RiskResult:
    hard_block: bool = False
    hard_block_reason: str | None = None
    risk_flags: list[str] = field(default_factory=list)
    free_status: str = "unknown"
    exchange_status: str = "unknown"
    automation_policy: str = "unknown"
    evidence: list[dict] = field(default_factory=list)
    matched: dict[str, list[str]] = field(default_factory=dict)


def _match(patterns: tuple[str, ...], text: str) -> list[str]:
    hits: list[str] = []
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            hits.append(match.group(0)[:120])
    return hits


def _domain_matches(entry_domain: str, host: str) -> bool:
    entry = (entry_domain or "").strip().lower().rstrip(".")
    host = (host or "").strip().lower().rstrip(".")
    if not entry or not host:
        return False
    return host == entry or host.endswith("." + entry)


def _active(entry, now: datetime) -> bool:
    expires_at = getattr(entry, "expires_at", None)
    if expires_at is None:
        return True
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at > now


def evaluate_risks(
    opportunity,
    page,
    *,
    host: str,
    blacklist_entries=(),
    whitelist_entries=(),
    now: datetime | None = None,
) -> RiskResult:
    """Deterministic hard-rule engine. Hard exclusions always win over any score."""
    now = now or datetime.now(timezone.utc)
    result = RiskResult()
    title = getattr(opportunity, "page_title", None) or getattr(page, "title", "") or ""
    description = getattr(opportunity, "page_description", None) or getattr(page, "description", "") or ""
    headings = " ".join(getattr(page, "headings", []) or [])
    body = getattr(page, "text_excerpt", lambda: "")() if callable(getattr(page, "text_excerpt", None)) else (page.text[:6000] if hasattr(page, "text") else "")
    url = getattr(opportunity, "normalized_url", "") or ""
    corpus = "\n".join([title, description, headings, body, url])
    scope = "\n".join([title, description, headings, url])  # stronger signals

    flags: list[str] = []
    evidence: list[dict] = []

    def add_flag(code: str, hits: list[str], source: str) -> None:
        if code not in flags:
            flags.append(code)
        evidence.append({"rule": code, "source": source, "matches": hits[:5]})

    # 1. Blacklist (exact or subdomain, non-expired)
    for entry in blacklist_entries:
        if _domain_matches(getattr(entry, "domain", ""), host) and _active(entry, now):
            code = getattr(entry, "reason_code", None) or "MANUAL_BLOCK"
            if code not in BLACKLIST_REASON_CODES:
                code = "MANUAL_BLOCK"
            result.hard_block = True
            result.hard_block_reason = code
            add_flag("BLACKLISTED", [getattr(entry, "domain", host)], "blacklist")
            if code not in flags:
                flags.append(code)
            result.evidence = evidence
            result.risk_flags = flags
            result.free_status = "unknown"
            result.exchange_status = "unknown"
            result.automation_policy = "unknown"
            return result

    # 2. Hard rules, ordered by severity.
    exchange_corpus = re.sub(
        "|".join(NO_EXCHANGE_PATTERNS), " ", corpus, flags=re.IGNORECASE
    )
    checks = [
        ("PAID_LINK_REQUIRED", PAID_PATTERNS, corpus),
        ("LINK_EXCHANGE_REQUIRED", LINK_EXCHANGE_PATTERNS, exchange_corpus),
        ("LINK_SELLING", LINK_SELLING_PATTERNS, corpus),
        ("SPAM_CONTENT", SPAM_PATTERNS, corpus),
        ("MALWARE_OR_SCAM", SCAM_PATTERNS, corpus),
        ("IRRELEVANT_LOW_VALUE", LOW_VALUE_PATTERNS, corpus),
    ]
    for code, patterns, haystack in checks:
        hits = _match(patterns, haystack)
        if hits:
            add_flag(code, hits, "rule")
            if not result.hard_block:
                result.hard_block = True
                result.hard_block_reason = code

    # Automation policy: explicit prohibition is recorded; when the site *only*
    # allows an automated path that it forbids (contradictory access policy), block.
    prohibited_hits = _match(AUTOMATION_PROHIBITED_PATTERNS, corpus)
    manual_hits = _match(MANUAL_ONLY_PATTERNS, corpus)
    allowed_hits = _match(AUTOMATION_ALLOWED_PATTERNS, corpus)
    if prohibited_hits:
        add_flag("AUTOMATION_PROHIBITED", prohibited_hits, "rule")
        result.automation_policy = "prohibited"
        if not result.hard_block:
            result.hard_block = True
            result.hard_block_reason = "AUTOMATION_PROHIBITED"
    elif manual_hits:
        add_flag("MANUAL_SUBMISSION_ONLY", manual_hits, "rule")
        result.automation_policy = "manual_only"
    elif allowed_hits:
        result.automation_policy = "allowed"
        evidence.append({"rule": "AUTOMATION_ALLOWED", "source": "rule", "matches": allowed_hits[:5]})

    # 3. Informational status inference (only if not hard blocked).
    if not result.hard_block:
        free_hits = _match(FREE_PATTERNS, scope) or _match(FREE_PATTERNS, corpus)
        if free_hits:
            result.free_status = "free"
            evidence.append({"rule": "FREE_SUBMISSION", "source": "rule", "matches": free_hits[:5]})
        no_exchange_hits = _match(NO_EXCHANGE_PATTERNS, corpus)
        if no_exchange_hits:
            result.exchange_status = "no_exchange"
            evidence.append({"rule": "NO_EXCHANGE_REQUIRED", "source": "rule", "matches": no_exchange_hits[:5]})

    # 4. Whitelist never bypasses hard rules; it only marks the page as trusted.
    for entry in whitelist_entries:
        if _domain_matches(getattr(entry, "domain", ""), host) and _active(entry, now):
            if "WHITELISTED" not in flags:
                flags.append("WHITELISTED")
            evidence.append({"rule": "WHITELISTED", "source": "whitelist", "matches": [getattr(entry, "domain", host)]})
            break

    result.risk_flags = flags
    result.evidence = evidence
    return result
