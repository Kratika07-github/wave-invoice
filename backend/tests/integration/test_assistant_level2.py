"""Chat assistant Phase 2: Level 2 (LLM only reads the question), the question
log, and teaching on the Unanswered Questions page. The LLM is faked."""
import json

import pytest

from app.assistant import llm_intent
from app.core import llm
from app.core.config import settings
from test_assistant import ask, world


class FakeL2:
    def __init__(self):
        self.answers = {}  # question -> dict the model "returns"
        self.calls = []
        self.fail = None

    def __call__(self, system, user):
        q = user.rsplit("Question: ", 1)[1]
        self.calls.append((system, user))
        if self.fail:
            raise llm_intent.Unavailable(self.fail)
        return json.dumps(self.answers.get(q, {"intent": None, "sure": False})), 900


@pytest.fixture()
def l2(monkeypatch):
    monkeypatch.setattr(settings, "assistant_llm_provider", "groq")
    monkeypatch.setattr(settings, "assistant_llm_model", "")
    fake = FakeL2()
    monkeypatch.setattr(llm_intent, "_call", fake)
    return fake


def log(biz):
    """One business's question log (not shown in the app), newest first, and what it learned."""
    from app.db.session import SessionLocal
    from app.models.assistant_log import AssistantExample, AssistantQuestion
    db = SessionLocal()
    try:
        qs = (db.query(AssistantQuestion).filter(AssistantQuestion.business_id == biz)
              .order_by(AssistantQuestion.asked_at.desc()).all())
        ex = db.query(AssistantExample).filter(AssistantExample.business_id == biz).all()
        return [(q.question, q.level, q.norm_text, q.chosen_intent, q.l2_error, q.status, str(q.business_id)) for q in qs], \
               [(e.text, e.intent, str(e.business_id)) for e in ex]
    finally:
        db.close()


def test_level2_understands_what_level1_could_not(api, l2):
    world(api)
    l2.answers["trash me kya hai"] = {"intent": "archived_invoices", "sure": True}
    r = ask(api, "trash me kya hai")
    assert r["intent"] == "archived_invoices" and r["level"] == 2
    # questions Level 1 is sure about never go to the LLM
    n = len(l2.calls)
    r = ask(api, "overdue invoices")
    assert r["level"] == 1 and len(l2.calls) == n


def test_only_the_question_is_sent(api, l2):
    world(api)
    ask(api, "trash me kya hai")
    system, user = l2.calls[-1]
    assert user.endswith("Question: trash me kya hai") and "Today:" in user
    for secret in ("Softcom", "Brightline", "Plain Co", "Dwellfox", "4,000", "INV-0001"):
        assert secret not in system and secret not in user


def test_level2_names_are_checked_against_our_data(api, l2):
    world(api)
    l2.answers["brite line ka hisaab kitab"] = {"intent": "receivables", "customer": "Brightline Technologies", "sure": True}
    r = ask(api, "brite line ka hisaab kitab")
    assert r["intent"] == "receivables" and r["level"] == 2 and "Brightline" in r["reply"]["text"]
    l2.answers["acme corp ka hisaab kitab"] = {"intent": "receivables", "customer": "Acme Corp", "sure": True}
    r = ask(api, "acme corp ka hisaab kitab")  # not our customer: answered for everyone, never invented
    assert r["intent"] == "receivables" and "Acme" not in r["reply"]["text"]


def test_level2_help_off_topic_unsure_and_errors(api, l2):
    world(api)
    l2.answers["password wala jugaad"] = {"intent": "help:app-password", "sure": True}
    r = ask(api, "password wala jugaad")
    assert r["intent"] == "help" and r["level"] == 2 and "App Password" in r["reply"]["text"]
    l2.answers["who won the match yesterday bro"] = {"intent": None, "sure": True}
    r = ask(api, "who won the match yesterday bro")
    assert r["level"] == 3 and "only help with this app" in r["reply"]["text"]
    l2.answers["paisa wala scene batao"] = {"intent": "receivables", "sure": False}
    r = ask(api, "paisa wala scene batao")
    assert r["level"] == 3 and r["reply"]["buttons"][0]["ask"]["intent"] == "receivables"
    l2.answers["zzqq wala scene"] = {"intent": "delete_everything", "sure": True}  # made-up intent
    r = ask(api, "zzqq wala scene")
    assert r["level"] == 3
    from datetime import date
    g = llm_intent.guess("zzqq wala scene", date(2026, 11, 4))
    assert g.intent is None and g.sure is False  # a made-up intent is "not sure", not "off topic"
    l2.fail = "groq 429: rate limit"
    r = ask(api, "kuch bhi random sawaal invoices ka")
    assert r["level"] == 3  # falls back quietly
    rows, _ = log(api.biz)
    assert any(r[4] == "groq 429: rate limit" for r in rows)


def pick(api, question, intent=None, topic=None):
    """Type a question the assistant doesn't get, then click a "Did you mean" button."""
    r = ask(api, question)
    assert r["level"] == 3, r
    btn = next(b for b in r["reply"]["buttons"]
               if b.get("ask") and (intent is None or b["ask"]["intent"] == intent)
               and (topic is None or b["ask"]["slots"].get("topic") == topic))
    return ask(api, state=r["state"], button=btn["ask"]), r


def test_learns_from_did_you_mean_clicks(api, l2):
    world(api)
    l2.fail = "off for this test"
    # "softcom ka hisaab kitab" isn't understood; the user picks "Money to collect" twice
    r, first = pick(api, "softcom ka hisaab kitab", "receivables")
    assert "learn_q" in first["state"] and r["intent"] == "receivables"
    assert ask(api, "softcom ka hisaab kitab")["level"] == 3  # one click is never enough
    pick(api, "softcom ka hisaab kitab", "receivables")
    r = ask(api, "pcb apps ka hisaab kitab")  # learned, with <customer>: works for every customer
    assert r["intent"] == "receivables" and r["level"] == 1 and "PCB" in r["reply"]["text"]
    _, examples = log(api.biz)
    assert ("<customer> ka hisaab kitab", "receivables") in [(t, i) for t, i, _ in examples]
    assert "learn_q" not in r["state"]


def test_typing_instead_of_clicking_teaches_nothing(api, l2):
    world(api)
    l2.fail = "off"
    for _ in range(3):
        r = ask(api, "softcom ka hisaab kitab")
        ask(api, "overdue invoices", state=r["state"])  # typed something else: not an answer to "Did you mean"
    assert log(api.biz)[1] == []
    # the main menu (after two misses) isn't a "Did you mean" either
    r1 = ask(api, "zzqq wala scene")
    r2 = ask(api, "zzqq wala scene phir se", state=r1["state"])
    assert "learn_q" not in r2["state"]


def test_learns_from_the_ai_after_three_times(api, l2):
    world(api)
    l2.answers["trash me kya hai"] = {"intent": "archived_invoices", "sure": True}
    for _ in range(3):
        r = ask(api, "trash me kya hai")
        assert r["level"] == 2
    n = len(l2.calls)
    r = ask(api, "trash me kya hai")
    assert r["intent"] == "archived_invoices" and r["level"] == 1 and len(l2.calls) == n  # no AI call now
    rows, _ = log(api.biz)
    assert rows[1][5] == "learned"


def test_learning_is_per_business(client, api, l2):
    from conftest import Api
    world(api)
    l2.fail = "off"
    pick(api, "softcom ka hisaab kitab", "receivables")
    pick(api, "softcom ka hisaab kitab", "receivables")
    other = Api(client)
    other.customer("Softcom Systems, Inc.")
    assert ask(other, "softcom ka hisaab kitab")["level"] == 3
    # a broken / other business's question id in the state is ignored
    from app.db.session import SessionLocal
    from app.models.assistant_log import AssistantQuestion
    db = SessionLocal()
    mine = str(db.query(AssistantQuestion.id).filter(AssistantQuestion.business_id == api.biz).first()[0])
    db.close()
    for bad in ("not-a-uuid", mine):
        r = ask(other, state={"learn_q": bad}, button={"intent": "receivables", "slots": {}})
        assert r["intent"] == "receivables"
    assert log(other.biz)[1] == []


def test_old_page_is_gone(api):
    assert api.get("/assistant/questions").status_code in (404, 405)
    assert api.get("/assistant/setup").status_code in (404, 405)


def test_groq_request_shape(monkeypatch):
    """The real call: small JSON request, no thinking tokens, one attempt."""
    from datetime import date
    sent = []

    def fake_post(url, headers, payload, timeout):
        sent.append((url, payload, timeout))
        body = {"choices": [{"message": {"content": '{"intent": "aging", "sure": true}'}}], "usage": {"total_tokens": 812}}
        return llm._Response(200, {}, json.dumps(body))

    monkeypatch.setattr(settings, "assistant_llm_provider", "groq")
    monkeypatch.setattr(settings, "assistant_llm_model", "")
    monkeypatch.setattr(llm, "_post", fake_post)
    g = llm_intent.guess("purana paisa kitna hai", date(2026, 11, 4))
    assert g.intent == "aging" and g.sure and g.tokens == 812
    url, payload, timeout = sent[0]
    assert url == llm.GROQ_URL and payload["model"] == "qwen/qwen3.8-27b" and payload["reasoning_effort"] == "none"
    assert payload["response_format"] == {"type": "json_object"} and payload["max_completion_tokens"] <= 200
    assert timeout == settings.assistant_llm_timeout_seconds
    monkeypatch.setattr(llm, "_post", lambda *a: llm._Response(429, {}, '{"error": {"message": "slow down"}}'))
    with pytest.raises(llm_intent.Unavailable):
        llm_intent.guess("purana paisa kitna hai", date(2026, 11, 4))
    assert len(sent) == 1  # no retries / waiting while the user waits
