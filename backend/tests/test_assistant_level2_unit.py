"""Assistant Level 2 (no network): the prompt, the off switch and reading the model's answer."""
from datetime import date

import pytest

from app.assistant import llm_intent
from app.core.config import settings


def test_prompt_lists_every_intent_and_guide_but_no_data():
    system = llm_intent.system_prompt()
    for name in ("overdue_invoices", "customer_details", "documents", "help:"):
        assert name in system
    user = llm_intent.user_prompt("softcom ka hisaab", date(2026, 11, 4), "receivables")
    assert user.endswith("Question: softcom ka hisaab") and "Today: 2026-11-04" in user
    assert len(system) < 6000  # small: it is sent with every Level 2 question


def test_off_without_a_key(monkeypatch):
    monkeypatch.setattr(settings, "assistant_llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "")
    assert not llm_intent.is_enabled()
    with pytest.raises(llm_intent.Unavailable):
        llm_intent.guess("kuch bhi", date(2026, 11, 4))
    monkeypatch.setattr(settings, "groq_api_key", "k")
    monkeypatch.setattr(settings, "assistant_llm_provider", "off")
    assert not llm_intent.is_enabled()


def test_reads_the_answer(monkeypatch):
    monkeypatch.setattr(settings, "assistant_llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "k")
    monkeypatch.setattr(llm_intent, "_call", lambda s, u: (
        '```json\n{"intent": "invoice_detail", "invoice": "inv 7", "month": "2026-10", "customer": "null", "sure": true}\n```', 700))
    g = llm_intent.guess("inv 7 ka total", date(2026, 11, 4))
    assert (g.intent, g.invoice, g.month, g.customer, g.sure, g.tokens) == ("invoice_detail", "INV-0007", (2026, 10), None, True, 700)
    monkeypatch.setattr(llm_intent, "_call", lambda s, u: ('{"intent": "help:not-a-guide", "sure": true}', 1))
    g = llm_intent.guess("x", date(2026, 11, 4))
    assert g.intent is None and g.sure is False
