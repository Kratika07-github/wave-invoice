"""Tiny provider-agnostic LLM client (Groq or Anthropic), stdlib only.

Two calls are all the document pipeline needs:
  complete_json(system, user)      -> dict   (reads text, answers in JSON)
  read_images(prompt, images)      -> str    (reads scanned pages / photos)

Which provider and models are used comes from .env (see config.py), so a
model Groq retires is fixed by editing one line there.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from app.core.config import settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 60
USER_AGENT = "wave-invoice-app/1.0 (+document-extraction)"


class LLMError(Exception):
    """A failure worth showing to the user as-is."""


@dataclass
class _Response:
    status: int
    headers: dict
    body: str


def _post(url: str, headers: dict, payload: dict, timeout: int) -> _Response:
    """The single network call. Tests replace this function."""
    # Groq sits behind Cloudflare, which blocks Python's default "Python-urllib"
    # User-Agent with 403 "error code: 1010". Send a normal one.
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **headers}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _Response(resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return _Response(exc.code, dict(exc.headers or {}), exc.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LLMError(f"Couldn't reach the AI service: {getattr(exc, 'reason', exc)}") from exc


# ---------------------------------------------------------------- config


def provider() -> str:
    return (settings.llm_provider or "groq").strip().lower()


def is_enabled() -> bool:
    if provider() == "anthropic":
        return bool(settings.anthropic_api_key.strip())
    return bool(settings.groq_api_key.strip())


def vision_enabled() -> bool:
    if provider() == "anthropic":
        return is_enabled()
    return is_enabled() and bool(settings.groq_vision_model.strip())


def describe() -> dict:
    """What the UI shows about the AI setup (never the key)."""
    if provider() == "anthropic":
        return {"enabled": is_enabled(), "provider": "anthropic", "model": settings.anthropic_model,
                "vision_model": settings.anthropic_model if is_enabled() else None}
    return {"enabled": is_enabled(), "provider": "groq", "model": settings.groq_model,
            "vision_model": settings.groq_vision_model if vision_enabled() else None}


# ---------------------------------------------------------------- requests


def _send(url: str, headers: dict, payload: dict, model: str) -> dict:
    last = ""
    for attempt in range(MAX_ATTEMPTS):
        resp = _post(url, headers, payload, settings.llm_timeout_seconds)
        if resp.status == 200:
            try:
                return json.loads(resp.body)
            except json.JSONDecodeError as exc:
                raise LLMError("The AI service sent back something unreadable.") from exc
        last = _error_text(resp.body)
        if resp.status in RETRY_STATUSES and attempt < MAX_ATTEMPTS - 1:
            time.sleep(_wait_seconds(resp, attempt))
            continue
        break
    raise LLMError(_friendly(resp.status, last, model))


def _wait_seconds(resp: _Response, attempt: int) -> float:
    for k, v in resp.headers.items():
        if k.lower() == "retry-after":
            try:
                return min(float(v), MAX_WAIT_SECONDS)
            except ValueError:
                pass
    return min(2.0 * (2**attempt), MAX_WAIT_SECONDS)


def _error_text(body: str) -> str:
    try:
        err = json.loads(body).get("error", {})
        return err.get("message", "") if isinstance(err, dict) else str(err)
    except (json.JSONDecodeError, AttributeError):
        return body[:300]


def _friendly(status: int, message: str, model: str) -> str:
    low = message.lower()
    if status == 403 and "1010" in message:
        return "The AI service blocked the request (403 / 1010). Update app/core/llm.py from the latest zip."
    if status == 401:
        return "The AI API key is invalid. Check GROQ_API_KEY / ANTHROPIC_API_KEY in backend/.env."
    if status == 404 or "model_not_found" in low or "does not exist" in low:
        return f"The AI model '{model}' isn't available. Change the model name in backend/.env."
    if status == 413 or "too large" in low or ("context" in low and "length" in low):
        return "The document is too long for the AI model in one go."
    if status == 429:
        return "The AI service's rate limit was reached. Wait a minute and press 'Extract again'."
    return f"AI service error ({status}): {message[:200] or 'no details'}"


def _groq_headers() -> dict:
    return {"Authorization": f"Bearer {settings.groq_api_key.strip()}", "Content-Type": "application/json"}


def _anthropic_headers() -> dict:
    return {
        "x-api-key": settings.anthropic_api_key.strip(),
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }


def complete_json(system: str, user: str, max_tokens: int = 6000) -> dict:
    """Ask for a JSON object and return it parsed."""
    if not is_enabled():
        raise LLMError("AI extraction is off. Add GROQ_API_KEY to backend/.env.")
    if provider() == "anthropic":
        payload = {
            "model": settings.anthropic_model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        data = _send(ANTHROPIC_URL, _anthropic_headers(), payload, settings.anthropic_model)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    else:
        payload = {
            "model": settings.groq_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_completion_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        if "gpt-oss" in settings.groq_model:
            payload["reasoning_effort"] = "low"  # fewer hidden tokens, same answer quality here
        try:
            data = _send(GROQ_URL, _groq_headers(), payload, settings.groq_model)
        except LLMError as exc:
            # If a future model rejects the optional knobs, retry plainly once.
            if "(400)" not in str(exc):
                raise
            payload.pop("reasoning_effort", None)
            payload.pop("response_format", None)
            data = _send(GROQ_URL, _groq_headers(), payload, settings.groq_model)
        text = data["choices"][0]["message"].get("content") or ""
    return parse_json(text)


def read_images(prompt: str, images: list[bytes], media_type: str = "image/jpeg", max_tokens: int = 6000) -> str:
    """Send page images (Groq: at most 3 per call) and return the model's text."""
    if not vision_enabled():
        raise LLMError("Reading scanned files needs GROQ_VISION_MODEL in backend/.env.")
    if provider() == "anthropic":
        content: list[dict] = [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(i).decode()}}
            for i in images
        ]
        content.append({"type": "text", "text": prompt})
        payload = {"model": settings.anthropic_model, "max_tokens": max_tokens,
                   "messages": [{"role": "user", "content": content}]}
        data = _send(ANTHROPIC_URL, _anthropic_headers(), payload, settings.anthropic_model)
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")

    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{base64.b64encode(i).decode()}"}}
        for i in images
    ]
    payload = {
        "model": settings.groq_vision_model,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0,
        "max_completion_tokens": max_tokens,
    }
    data = _send(GROQ_URL, _groq_headers(), payload, settings.groq_vision_model)
    text = data["choices"][0]["message"].get("content") or ""
    # Some reasoning models wrap their thinking in <think> tags.
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def parse_json(text: str) -> dict:
    """Parse a JSON object even if the model wrapped it in ``` fences or prose."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("The AI didn't return valid JSON.") from None
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError("The AI didn't return valid JSON.") from exc
    if not isinstance(value, dict):
        raise LLMError("The AI didn't return a JSON object.")
    return value
