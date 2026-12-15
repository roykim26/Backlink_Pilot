from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
SUPPORTED_LANGUAGES = ("ja", "en")


@dataclass(frozen=True)
class RenderedDraft:
    language: str
    template_version: str
    model_version: str
    subject: str
    message_body: str
    form_fields: list[dict[str, Any]]


@lru_cache(maxsize=4)
def _load_template(language: str) -> dict[str, Any]:
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"unsupported submission language: {language}")
    path = TEMPLATES_DIR / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_template(language: str) -> dict[str, Any]:
    """Return the raw template definition (copy-safe for API serialization)."""
    return json.loads(json.dumps(_load_template(language), ensure_ascii=False))


def list_templates() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for language in SUPPORTED_LANGUAGES:
        raw = load_template(language)
        items.append(
            {
                "language": raw["language"],
                "version": raw["version"],
                "model_version": raw["model_version"],
                "site": raw["site"],
                "introduction": raw["introduction"],
                "subject": raw["subject"],
                "message_template": raw["message_template"],
                "form_fields": raw["form_fields"],
                "notes": raw.get("notes", []),
            }
        )
    return items


def default_language(opportunity_language: str | None) -> str:
    value = (opportunity_language or "").strip().lower()
    return "ja" if value.startswith("ja") else "en"


def render_draft(language: str, *, page_title: str | None, domain: str, url: str) -> RenderedDraft:
    raw = load_template(language)
    title = (page_title or "").strip() or domain
    values = {"page_title": title, "domain": domain, "url": url}
    message = raw["message_template"]
    subject = raw["subject"]
    for key, value in values.items():
        message = message.replace("{" + key + "}", value)
        subject = subject.replace("{" + key + "}", value)
    form_fields = json.loads(json.dumps(raw["form_fields"], ensure_ascii=False))
    return RenderedDraft(
        language=raw["language"],
        template_version=raw["version"],
        model_version=raw["model_version"],
        subject=subject,
        message_body=message,
        form_fields=form_fields,
    )
