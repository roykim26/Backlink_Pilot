from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "head"}
MAX_TEXT_CHARS = 600_000
MAX_LINKS = 400
LINK_SCHEMES = ("http://", "https://")


@dataclass
class LinkInfo:
    href: str
    text: str
    rels: list[str] = field(default_factory=list)
    is_external: bool = False

    def to_dict(self) -> dict:
        return {"href": self.href, "text": self.text[:200], "rels": self.rels, "is_external": self.is_external}


@dataclass
class FormInfo:
    action: str = ""
    method: str = "get"
    input_names: list[str] = field(default_factory=list)
    has_email_input: bool = False
    has_textarea: bool = False
    has_password_input: bool = False
    submit_text: str = ""
    is_search: bool = False
    is_submission: bool = False

    def to_dict(self) -> dict:
        return {
            "action": self.action[:500],
            "method": self.method[:10],
            "input_names": self.input_names[:20],
            "has_email_input": self.has_email_input,
            "has_textarea": self.has_textarea,
            "has_password_input": self.has_password_input,
            "submit_text": self.submit_text[:200],
            "is_search": self.is_search,
            "is_submission": self.is_submission,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FormInfo":
        return cls(
            action=str(data.get("action") or ""),
            method=str(data.get("method") or "get"),
            input_names=[str(n) for n in (data.get("input_names") or [])],
            has_email_input=bool(data.get("has_email_input")),
            has_textarea=bool(data.get("has_textarea")),
            has_password_input=bool(data.get("has_password_input")),
            submit_text=str(data.get("submit_text") or ""),
            is_search=bool(data.get("is_search")),
            is_submission=bool(data.get("is_submission")),
        )


@dataclass
class ExtractedPage:
    title: str = ""
    description: str = ""
    language: str | None = None
    meta_robots: str = ""
    canonical_url: str | None = None
    generator: str = ""
    headings: list[str] = field(default_factory=list)
    text: str = ""
    links: list[LinkInfo] = field(default_factory=list)
    form_count: int = 0
    has_contact_link: bool = False
    has_about_link: bool = False
    has_privacy_link: bool = False
    has_login_link: bool = False
    forms: list[FormInfo] = field(default_factory=list)
    mailto_emails: list[str] = field(default_factory=list)
    submission_links: list[str] = field(default_factory=list)

    def external_links(self) -> list[LinkInfo]:
        return [link for link in self.links if link.is_external]

    def internal_links(self) -> list[LinkInfo]:
        return [link for link in self.links if not link.is_external]

    def nofollow_external_count(self) -> int:
        return sum(1 for link in self.external_links() if "nofollow" in link.rels)

    def sponsored_count(self) -> int:
        return sum(1 for link in self.external_links() if "sponsored" in link.rels or "nofollow" in link.rels)

    def submission_forms(self) -> list[FormInfo]:
        return [form for form in self.forms if form.is_submission]

    def search_forms(self) -> list[FormInfo]:
        return [form for form in self.forms if form.is_search]

    def text_excerpt(self, limit: int = 6000) -> str:
        return re.sub(r"\s+", " ", self.text).strip()[:limit]

    def to_storage(self) -> dict:
        return {
            "title": self.title[:300],
            "description": self.description[:1000],
            "language": self.language,
            "meta_robots": self.meta_robots[:200],
            "canonical_url": self.canonical_url,
            "generator": self.generator[:200],
            "headings": self.headings[:30],
            "text_excerpt": self.text_excerpt(),
            "text_length": len(self.text),
            "links_count": len(self.links),
            "external_links_count": len(self.external_links()),
            "internal_links_count": len(self.internal_links()),
            "nofollow_external_count": self.nofollow_external_count(),
            "sponsored_count": self.sponsored_count(),
            "external_links_sample": [link.to_dict() for link in self.external_links()[:60]],
            "internal_links_sample": [link.to_dict() for link in self.internal_links()[:20]],
            "form_count": self.form_count,
            "has_contact_link": self.has_contact_link,
            "has_about_link": self.has_about_link,
            "has_privacy_link": self.has_privacy_link,
            "has_login_link": self.has_login_link,
            "forms": [form.to_dict() for form in self.forms[:8]],
            "mailto_emails": self.mailto_emails[:10],
            "submission_links": self.submission_links[:20],
        }


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _same_site(host_a: str, host_b: str) -> bool:
    if not host_a or not host_b:
        return False
    a = host_a[4:] if host_a.startswith("www.") else host_a
    b = host_b[4:] if host_b.startswith("www.") else host_b
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _is_social_share_url(url: str) -> bool:
    host = _host(url)
    try:
        path = urlsplit(url).path.lower()
    except ValueError:
        return False
    if host in {"b.hatena.ne.jp", "b.st-hatena.com"} and path.startswith("/entry/"):
        return True
    if host in {"twitter.com", "x.com"} and ("/intent/" in path or "/share" in path):
        return True
    if host.endswith("facebook.com") and ("/sharer" in path or "/share" in path):
        return True
    if host == "social-plugins.line.me":
        return True
    if host.endswith("linkedin.com") and "/share" in path:
        return True
    if host.endswith("pinterest.com") and "/pin/create" in path:
        return True
    if host.endswith("getpocket.com") and ("/save" in path or "/edit" in path):
        return True
    if host.endswith("reddit.com") and "/submit" in path:
        return True
    if host.endswith("hatenabookmark.com") and "/entry/" in path:
        return True
    return False

class _Extractor(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.base_host = _host(base_url)
        self.page = ExtractedPage()
        self._skip_depth = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_body = False
        self._heading_tag: str | None = None
        self._heading_parts: list[str] = []
        self._anchor: dict | None = None
        self._text_parts: list[str] = []
        self._text_len = 0
        self._seen_links: set[tuple[str, str]] = set()
        self._form: FormInfo | None = None
        self._input_names: list[str] = []
        self._button_parts: list[str] = []
        self._in_button = False
        self._button_is_submit = False

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        attr = {str(k).lower(): (v or "") for k, v in attrs}
        if tag in SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag == "html":
            lang = (attr.get("lang") or "").strip().lower()
            if lang:
                self.page.language = lang.split("-")[0].split("_")[0]
            return
        if tag == "body":
            self._in_body = True
            return
        if tag == "title":
            self._in_title = True
            return
        if tag == "meta":
            name = (attr.get("name") or "").strip().lower()
            prop = (attr.get("property") or "").strip().lower()
            content = _clean(attr.get("content") or "")
            if name == "description" and not self.page.description:
                self.page.description = content[:1000]
            elif name == "robots":
                self.page.meta_robots = content.lower()[:200]
            elif name == "generator" and not self.page.generator:
                self.page.generator = content[:200]
            elif prop in {"og:description"} and not self.page.description:
                self.page.description = content[:1000]
            elif prop == "og:title" and not self.page.title:
                self.page.title = content[:300]
            return
        if tag == "link":
            rel = (attr.get("rel") or "").strip().lower()
            href = (attr.get("href") or "").strip()
            if "canonical" in rel.split() and href:
                absolute = urljoin(self.base_url, href)
                if absolute.lower().startswith(LINK_SCHEMES):
                    self.page.canonical_url = absolute[:1000]
            return
        if tag == "form":
            self.page.form_count += 1
            if self._form is not None:
                self._finish_form()
            action = (attr.get("action") or "").strip()
            self._form = FormInfo(
                action=urljoin(self.base_url, action) if action else self.base_url,
                method=(attr.get("method") or "get").lower()[:10],
            )
            self._input_names = []
            return
        if self._form is not None:
            if tag == "input":
                name = (attr.get("name") or "").strip().lower()
                placeholder = (attr.get("placeholder") or "").strip().lower()
                input_type = (attr.get("type") or "text").strip().lower()
                if input_type in {"submit", "button", "image"}:
                    value = _clean(attr.get("value") or "")
                    if value:
                        parts = [self._form.submit_text, value] if self._form.submit_text else [value]
                        self._form.submit_text = _clean(" ".join(parts))[:200]
                    return
                if name:
                    self._form.input_names.append(name[:60])
                probe = f"{name} {placeholder}"
                if input_type == "email" or any(k in probe for k in ("email", "mail", "メール")):
                    self._form.has_email_input = True
                if input_type == "password" or any(k in name for k in ("password", "passwd", "pwd", "パスワード")):
                    self._form.has_password_input = True
                return
            if tag == "textarea":
                self._form.has_textarea = True
                name = (attr.get("name") or "").strip().lower()
                if name:
                    self._form.input_names.append(name[:60])
                return
            if tag == "button":
                self._in_button = True
                self._button_parts = []
                button_type = (attr.get("type") or "submit").strip().lower()
                self._button_is_submit = button_type in {"submit", ""}
                return
        if tag in {"h1", "h2", "h3"}:
            self._heading_tag = tag
            self._heading_parts = []
            return
        if tag == "a":
            href = (attr.get("href") or "").strip()
            rel = (attr.get("rel") or "").strip().lower()
            self._anchor = {"href": href, "rels": rel.split(), "text": []}
            return

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if tag == "title":
            self._in_title = False
            if not self.page.title:
                self.page.title = _clean(" ".join(self._title_parts))[:300]
            return
        if tag == "body":
            self._in_body = False
            return
        if tag == self._heading_tag:
            heading = _clean(" ".join(self._heading_parts))
            if heading and len(self.page.headings) < 30:
                self.page.headings.append(heading[:200])
            self._heading_tag = None
            self._heading_parts = []
            return
        if tag == "a" and self._anchor is not None:
            self._finish_anchor()
            return
        if tag == "button" and self._in_button and self._form is not None:
            self._in_button = False
            text = _clean(" ".join(self._button_parts))
            if text and self._button_is_submit:
                parts = [self._form.submit_text, text] if self._form.submit_text else [text]
                self._form.submit_text = _clean(" ".join(parts))[:200]
            self._button_parts = []
            return
        if tag == "form" and self._form is not None:
            self._finish_form()
            return

    def handle_data(self, data: str) -> None:
        if self._in_title:
            if len(self._title_parts) < 50:
                self._title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        if self._heading_tag and len(self._heading_parts) < 50:
            self._heading_parts.append(data)
        if self._in_button and len(self._button_parts) < 30:
            self._button_parts.append(data)
        if self._anchor is not None and len(self._anchor["text"]) < 50:
            self._anchor["text"].append(data)
        if self._in_body and self._text_len < MAX_TEXT_CHARS:
            stripped = data.strip()
            if stripped:
                self._text_parts.append(stripped)
                self._text_len += len(stripped) + 1

    def _finish_anchor(self) -> None:
        anchor = self._anchor
        self._anchor = None
        if anchor is None:
            return
        href = anchor["href"]
        if not href or href.startswith("#") or href.lower().startswith(("javascript:", "tel:")):
            return
        if href.lower().startswith("mailto:"):
            address = href[7:].split("?", 1)[0].strip().lower()
            if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", address) and address not in self.page.mailto_emails and len(self.page.mailto_emails) < 10:
                self.page.mailto_emails.append(address)
            return
        absolute = urljoin(self.base_url, href)
        if not absolute.lower().startswith(LINK_SCHEMES):
            return
        text = _clean(" ".join(anchor["text"]))
        link_host = _host(absolute)
        is_external = not _same_site(link_host, self.base_host)
        lowered = absolute.lower()
        haystack = f"{lowered} {text.lower()}"
        if "contact" in haystack or "お問い合わせ" in haystack or "contact" in lowered:
            self.page.has_contact_link = True
        if "about" in lowered or "/会社概要" in haystack or "about-us" in lowered or "運営者" in haystack:
            self.page.has_about_link = True
        if "privacy" in lowered or "プライバシー" in haystack:
            self.page.has_privacy_link = True
        if any(part in lowered for part in ("/login", "/signin", "/sign-in", "/register", "/signup")):
            self.page.has_login_link = True
        submission_haystack = f"{lowered} {text.lower()}"
        if (not _is_social_share_url(absolute)) and any(
            keyword in submission_haystack
            for keyword in (
                "contact", "inquiry", "toiawase", "お問い合わせ", "問い合わせ", "ご連絡",
                "link-add", "add-url", "addurl", "submit", "entry", "apply", "application",
                "掲載", "応募", "申請", "投稿", "リンク追加", "リンク募集", "リンクについて", "登録フォーム",
            )
        ):
            if absolute[:1000] not in self.page.submission_links and len(self.page.submission_links) < 20:
                self.page.submission_links.append(absolute[:1000])
        key = (absolute[:1000], text[:200])
        if key in self._seen_links or len(self.page.links) >= MAX_LINKS:
            return
        self._seen_links.add(key)
        self.page.links.append(LinkInfo(href=absolute[:1000], text=text[:200], rels=anchor["rels"], is_external=is_external))

    def _finish_form(self) -> None:
        form = self._form
        self._form = None
        if form is None:
            return
        action = urljoin(self.base_url, form.action) if form.action else self.base_url
        form.action = action
        names = [n.lower() for n in form.input_names]
        text = f"{action.lower()} {' '.join(names)} {form.submit_text.lower()}"
        search_names = {"q", "s", "query", "search", "keyword", "keywords", "word", "words", "kw", "search_query", "検索", "キーワード"}
        search_action = any(k in action.lower() for k in ("search", "/検索", "query"))
        is_comment = any(k in text for k in ("comment", "コメント", "discussion", "reply"))
        has_search_name = any(n in search_names for n in names)
        has_search_button = any(k in form.submit_text.lower() for k in ("search", "検索", "搜尋", "搜索"))
        is_search = (not form.has_password_input) and (not is_comment) and (
            (has_search_name and (search_action or has_search_button or len(names) <= 2))
            or (search_action and not names and not form.has_textarea)
        )
        submission_action = any(
            k in action.lower()
            for k in ("contact", "inquiry", "toiawase", "apply", "entry", "submit", "entry", "register", "request", "suggest", "link-add", "add-url")
        )
        submission_fields = any(n in {"url", "link", "homepage", "website", "site", "title", "name", "company", "description"} for n in names)
        submission_text_hit = any(
            k in text
            for k in (
                "contact", "inquiry", "apply", "entry", "submit", "request", "お問い合わせ", "問い合わせ",
                "応募", "申込", "登録", "申請", "投稿", "送信", "掲載", "ご連絡",
            )
        )
        is_submission = (not form.has_password_input) and (not is_search) and (not is_comment) and (
            submission_action
            or (form.has_textarea and (form.has_email_input or submission_fields))
            or (form.has_email_input and submission_fields)
            or (submission_text_hit and (form.has_email_input or form.has_textarea or submission_fields))
        )
        form.is_search = bool(is_search)
        form.is_submission = bool(is_submission)
        if len(self.page.forms) < 8:
            self.page.forms.append(form)


def _guess_language(text: str) -> str | None:
    sample = text[:4000]
    if not sample.strip():
        return None
    kana = sum(1 for ch in sample if "\u3040" <= ch <= "\u30ff")
    hangul = sum(1 for ch in sample if "\uac00" <= ch <= "\ud7af")
    cjk = sum(1 for ch in sample if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in sample if ch.isascii() and ch.isalpha())
    if kana >= 5:
        return "ja"
    if hangul >= 10:
        return "ko"
    if cjk >= 10 and cjk > latin:
        return "zh"
    if latin >= 10:
        return "en"
    return None


def extract_html(html_text: str, base_url: str) -> ExtractedPage:
    parser = _Extractor(base_url)
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:  # noqa: BLE001 - tolerate malformed HTML
        pass
    if parser._anchor is not None:
        parser._finish_anchor()
    if parser._form is not None:
        parser._finish_form()
    page = parser.page
    if not page.title:
        page.title = _clean(" ".join(parser._title_parts))[:300]
    page.text = "\n".join(parser._text_parts)[:MAX_TEXT_CHARS]
    if not page.language:
        page.language = _guess_language(page.text)
    return page
