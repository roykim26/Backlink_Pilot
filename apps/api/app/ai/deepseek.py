from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import httpx

from app.ai.prompt import SYSTEM_PROMPT, render_user_prompt, validate_ai_output
from app.config import Settings


@dataclass
class AiCallResult:
    status: str  # success | failed | invalid
    parsed: dict | None = None
    confidence: float | None = None
    request_body: dict = field(default_factory=dict)
    response_body: dict | None = None
    error_message: str | None = None
    validation_errors: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def estimate_cost(settings: Settings, input_tokens: int, output_tokens: int) -> float:
    cost = (
        input_tokens / 1_000_000.0 * float(settings.ai_input_cost_per_million_usd)
        + output_tokens / 1_000_000.0 * float(settings.ai_output_cost_per_million_usd)
    )
    return round(max(0.0, cost), 6)


def _extract_json(text: str):
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise ValueError("AI 响应不是合法 JSON")


def _build_request_body(settings: Settings, input_payload: dict) -> dict:
    return {
        "model": settings.deepseek_chat_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": render_user_prompt(input_payload)},
        ],
        "temperature": 0,
        "max_tokens": settings.ai_max_output_tokens,
        "response_format": {"type": "json_object"},
        "stream": False,
    }


async def call_deepseek(
    settings: Settings,
    input_payload: dict,
    *,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AiCallResult:
    url = settings.deepseek_api_base_url.rstrip("/") + "/chat/completions"
    request_body = _build_request_body(settings, input_payload)
    result = AiCallResult(status="failed", request_body=request_body)
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}", "Content-Type": "application/json"}
    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(timeout=settings.ai_timeout_seconds, transport=transport)
    try:
        response = await client.post(url, json=request_body, headers=headers)
    except httpx.TimeoutException:
        result.error_message = "AI 请求超时"
        return result
    except httpx.HTTPError as exc:
        result.error_message = f"AI 请求失败：{type(exc).__name__}"
        return result
    finally:
        if owns_client:
            await client.aclose()
    if response.status_code != 200:
        result.error_message = f"AI 接口返回 HTTP {response.status_code}"
        return result
    try:
        data = response.json()
    except ValueError:
        result.error_message = "AI 响应不是 JSON"
        return result
    if not isinstance(data, dict):
        result.error_message = "AI 响应结构异常"
        return result
    result.response_body = data
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    prompt_tokens = usage.get("prompt_tokens") or 0
    completion_tokens = usage.get("completion_tokens") or 0
    try:
        result.input_tokens = int(prompt_tokens)
        result.output_tokens = int(completion_tokens)
    except (TypeError, ValueError):
        result.input_tokens = 0
        result.output_tokens = 0
    result.cost_usd = estimate_cost(settings, result.input_tokens, result.output_tokens)
    try:
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("content 不是字符串")
    except (KeyError, IndexError, TypeError, ValueError):
        result.error_message = "AI 响应缺少 choices[0].message.content"
        return result
    try:
        raw_payload = _extract_json(content)
    except ValueError as exc:
        result.error_message = str(exc)
        result.status = "invalid"
        return result
    parsed, errors = validate_ai_output(raw_payload)
    if errors:
        result.error_message = "; ".join(errors[:5])
        result.validation_errors = errors
        result.status = "invalid"
        result.response_body = {"raw": raw_payload, "usage": usage}
        return result
    result.status = "success"
    result.parsed = parsed
    confidence = parsed.get("confidence")
    if confidence is None:
        evidences = parsed.get("evidence") or []
        confidence = max((e.get("confidence", 0.0) for e in evidences), default=0.0) if evidences else 0.4
        confidence = min(0.7, max(0.2, float(confidence)))
    result.confidence = round(max(0.0, min(1.0, float(confidence))), 3)
    return result