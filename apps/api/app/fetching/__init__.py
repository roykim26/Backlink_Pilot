"""Sprint 3 safe fetching: robots, rate limiting, HTML extraction."""

from app.fetching.extract import ExtractedPage, LinkInfo, extract_html
from app.fetching.fetcher import PageFetchOutcome, detect_captcha, fetch_page
from app.fetching.rate_limit import RateLimitDecision, reserve_fetch_slot
from app.fetching.robots import RobotsResult, check_robots

__all__ = [
    "ExtractedPage",
    "LinkInfo",
    "PageFetchOutcome",
    "RateLimitDecision",
    "RobotsResult",
    "check_robots",
    "detect_captcha",
    "extract_html",
    "fetch_page",
    "reserve_fetch_slot",
]