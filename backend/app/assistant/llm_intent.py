"""Level 2: ask a small LLM WHAT the user wants, never to answer it.

Only the question text (plus "the last question was about X") is sent. The
model picks one of our intents / guides and copies any name, month or
invoice number it sees; the backend then checks those against its own data,
fetches the answer itself and words it with the normal templates.

One quick attempt, no retries: a chat user is waiting, so on any problem
(no key, timeout, rate limit, bad JSON) the caller falls back to Level 3.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from app.assistant.intents import INTENTS
from app.assistant.matcher import help_topics
from app.core import llm
from app.core.config import settings

DEFAULT_MODEL = {"groq": "qwen/qwen3.8-27b", "anthropic": "claude-haiku-5-5"}

# One line per intent: what it answers (kept short: every word is sent on each call).
INTENT_HINTS = {
    "overdue_invoices": "which invoices / clients are late: past the due date and unpaid",
    "approval_pending": "AI-made invoices waiting for the user to approve",
    "invoice_list": "list invoices (any status) for a customer / month / consultant",
    "archived_invoices": "list what is in the Archive / trash / deleted or rejected invoices",
    "invoice_detail": "one invoice's status, amount, due date, payments",
    "invoice_sources": "which timesheets / documents one invoice was made from",
    "timesheets_received": "timesheets that came in (by month / customer / consultant)",
    "timesheets_missing": "consultants whose timesheet hasn't come yet",
    "timesheets_need_input": "timesheets the app couldn't bill (problem, needs the user)",
    "why_not_billed": "was a consultant's invoice made or not, and why not",
    "hours_worked": "hours a consultant worked",
    "email_intake": "timesheets / files that came by email",
    "receivables": "total amount still to collect / due (overall or per customer)",
    "aging": "how old the unpaid money is (30/60/90 days)",
    "payments_received": "payments that came in (today / this week / month)",
    "month_summary": "how much was billed in a month, per customer / consultant",
    "consultant_rate": "a consultant's billing rate",
    "customer_terms": "a customer's payment terms, PO, invoicing rules, where invoices are emailed",
    "contract_expiry": "end dates: contracts / POs / assignments ending or expiring soon",
    "customer_details": "a customer's contact info and overview, or the list of customers",
    "documents": "which documents / files we have or were uploaded (timesheets, POs, MSAs, SOWs)",
    "document_detail": "explain what one named file says (its PO, rates, dates, hours)",
    "dashboard_numbers": "dashboard numbers: cash flow, profit & loss, net income, expenses, what we owe / are owed",
    "ai_billing_status": "is AI billing on, when it last ran, what it made / skipped",
    "invoice_pdf": "download / get the PDF of one invoice",
    "small_talk": "greetings, thanks, what can you do",
}

SYSTEM = """You route questions for an invoicing app used by an IT staffing company.
The user may write English, Hindi or Hinglish, with typos. Pick what they want.
Reply with JSON only:
{"intent": "<one name below, or "help:<guide>", or null>",
 "customer": "<company name as written, or null>", "person": "<consultant name as written, or null>",
 "invoice": "<invoice number like INV-0004, or null>", "month": "<YYYY-MM or null>",
 "sure": true|false}
Use null intent when the question is not about this app. "sure" is false when two answers fit.
Questions asking HOW to do something in the app go to a help guide; questions asking WHAT / WHICH / HOW MUCH
about the user's data go to an intent.
Intents:
"""


@dataclass
class Guess:
    intent: str | None  # an intent name, "help:<slug>", or None (not about the app)
    sure: bool
    customer: str | None = None
    person: str | None = None
    invoice: str | None = None
    month: tuple[int, int] | None = None
    tokens: int = 0
    raw: dict = field(default_factory=dict)


class Unavailable(Exception):
    """Level 2 can't be used right now (off, no key, error). The text is for the log."""


def provider() -> str:
    p = (settings.assistant_llm_provider or "off").strip().lower()
    return p if p in ("groq", "anthropic") else "off"


def model() -> str:
    return (settings.assistant_llm_model or "").strip() or DEFAULT_MODEL.get(provider(), "")


def is_enabled() -> bool:
    p = provider()
    if p == "groq":
        return bool(settings.groq_api_key.strip())
    if p == "anthropic":
        return bool(settings.anthropic_api_key.strip())
    return False


def system_prompt() -> str:
    lines = [f"- {i.name}: {INTENT_HINTS.get(i.name, i.title)}" for i in INTENTS]
    lines.append("Help guides (use \"help:<guide>\"):")
    lines.append(", ".join(f"{t.slug} ({t.title})" for t in help_topics()))
    return SYSTEM + "\n".join(lines)


def user_prompt(question: str, today: date, last_intent: str | None) -> str:
    out = [f"Today: {today.isoformat()}"]
    if last_intent:
        out.append(f"The previous question was about: {INTENT_HINTS.get(last_intent, last_intent)}")
    out.append(f"Question: {question.strip()[:500]}")
    return "\n".join(out)


def _call(system: str, user: str) -> tuple[str, int]:
    """Send one request; returns (text, tokens used). Raises Unavailable."""
    p, m = provider(), model()
    timeout = settings.assistant_llm_timeout_seconds
    if p == "anthropic":
        payload = {"model": m, "max_tokens": 200, "system": system, "messages": [{"role": "user", "content": user}]}
        resp = llm._post(llm.ANTHROPIC_URL, llm._anthropic_headers(), payload, timeout)
    else:
        payload = {"model": m, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                   "temperature": 0, "max_completion_tokens": 200, "response_format": {"type": "json_object"}}
        if m.startswith("qwen/"):
            payload["reasoning_effort"] = "none"  # instruct mode: no hidden thinking tokens
        elif "gpt-oss" in m:
            payload["reasoning_effort"] = "low"
        resp = llm._post(llm.GROQ_URL, llm._groq_headers(), payload, timeout)
    if resp.status != 200:
        raise Unavailable(f"{p} {resp.status}: {llm._error_text(resp.body)[:150]}")
    try:
        data = json.loads(resp.body)
    except json.JSONDecodeError as exc:
        raise Unavailable("unreadable response") from exc
    if p == "anthropic":
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        u = data.get("usage") or {}
        tokens = int(u.get("input_tokens", 0)) + int(u.get("output_tokens", 0))
    else:
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        tokens = int((data.get("usage") or {}).get("total_tokens", 0))
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip(), tokens


def _clean(v) -> str | None:
    if not isinstance(v, str):
        return None
    v = v.strip()
    return v if v and v.lower() not in ("null", "none", "n/a") else None


def guess(question: str, today: date, last_intent: str | None = None) -> Guess:
    """What the question is asking for. Raises Unavailable on any problem."""
    if not is_enabled():
        raise Unavailable("off")
    try:
        text, tokens = _call(system_prompt(), user_prompt(question, today, last_intent))
    except llm.LLMError as exc:
        raise Unavailable(str(exc)[:150]) from exc
    try:
        raw = llm.parse_json(text)
    except llm.LLMError as exc:
        raise Unavailable("no JSON") from exc
    names = {i.name for i in INTENTS}
    slugs = {t.slug for t in help_topics()}
    intent = _clean(raw.get("intent"))
    sure = raw.get("sure") is not False
    if intent and intent.startswith("help:"):
        intent = intent if intent[5:] in slugs else None
    elif intent not in names:
        intent = None
    if intent is None and _clean(raw.get("intent")):
        sure = False  # it named something we don't have: don't treat that as "not about the app"
    month = None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", _clean(raw.get("month")) or "")
    if m and 1 <= int(m.group(2)) <= 12:
        month = (int(m.group(1)), int(m.group(2)))
    inv = _clean(raw.get("invoice"))
    if inv:
        n = re.search(r"(\d+)", inv)
        inv = f"INV-{int(n.group(1)):04d}" if n else None
    return Guess(intent=intent, sure=sure, customer=_clean(raw.get("customer")),
                 person=_clean(raw.get("person")), invoice=inv, month=month, tokens=tokens, raw=raw)
