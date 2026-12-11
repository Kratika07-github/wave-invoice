"""Fixes from the user's 5 Nov test run."""
from datetime import date

from test_assistant import ask, world


def test_what_about_keeps_the_topic(api):
    world(api)
    r = ask(api, "Show Softcom's invoices")
    assert r["intent"] == "invoice_list"
    r = ask(api, "What about PCB?", state=r["state"])
    assert r["intent"] == "invoice_list" and "PCB Apps" in r["reply"]["text"], r["reply"]["text"]
    r = ask(api, "aur plain co ka", state=r["state"])
    assert r["intent"] == "invoice_list" and "Plain Co" in r["reply"]["text"]
    # a fresh "what about X" with nothing before is still the customer
    r = ask(api, "what about PCB?")
    assert r["intent"] == "customer_details"
    # more than a bare follow-up: answered as asked
    r = ask(api, "Show Softcom's invoices")
    r = ask(api, "what about PCB payment terms", state=r["state"])
    assert r["intent"] == "customer_terms"
    r = ask(api, "How many hours did Arjun work?")
    r = ask(api, "what about Kavya?", state=r["state"])
    assert r["intent"] == "hours_worked" and "Kavya" in r["reply"]["text"]


def test_explain_the_po(api):
    world(api)
    for q in ("Explain the PO", "28. Explain the PO", "PO samjhao", "explain the msa"):
        r = ask(api, q)
        assert r["intent"] == "document_detail", (q, r["intent"])
        assert "Which document" in r["reply"]["text"], (q, r["reply"]["text"])
    r = ask(api, "Explain the PO")
    labels = [b["label"] for b in r["reply"]["buttons"]]
    assert labels and all("PO" in l or "WO" in l for l in labels), labels
    r = ask(api, button=r["reply"]["buttons"][0]["ask"], state=r["state"])
    assert r["intent"] == "document_detail" and "Which document" not in r["reply"]["text"]
    r = ask(api, "explain the msa")
    assert all("MSA" in b["label"] for b in r["reply"]["buttons"])
    # payment terms questions stay payment terms
    assert ask(api, "What are Softcom's payment terms?")["intent"] == "customer_terms"


def test_invoices_for_the_work_month(api):
    world(api)
    from test_ai_billing import OUT  # noqa: F401  (world has AI invoices for October 2026 work)
    r = ask(api, "Show invoices for October")
    t = r["reply"]["text"]
    assert r["intent"] == "invoice_list"
    if date.today().month != 10 and t.startswith("No invoices"):  # the AI invoices are dated today
        assert "by invoice date" in t and "work done in October" in t, t
        assert len(r["reply"]["items"]) >= 1


def test_timesheets_this_month_early(api, monkeypatch):
    world(api)
    r = ask(api, "Whose timesheets came in this month?")
    t = r["reply"]["text"]
    # The world's timesheets are October 2026 work: "this month, none yet, here's last month's"
    # only applies in November 2026. Other months: just "none this month".
    if (date.today().year, date.today().month) == (2026, 11):
        assert t.startswith(f"No timesheets for {date.today():%B %Y} work yet.") and "October 2026" in t, t
        assert len(r["reply"]["items"]) >= 4


def test_named_month_is_not_switched(api):
    world(api)
    r = ask(api, "november ke timesheets")
    if date.today().month == 11:
        assert r["state"]["month"][1] == 11 and r["reply"]["text"].startswith("No timesheets")
    r = ask(api, "is mahine ke timesheets aaye kya")
    if (date.today().year, date.today().month) == (2026, 11):  # last month = the world's October work
        assert "work yet" in r["reply"]["text"]
    elif date.today().month != 10:
        assert r["reply"]["text"].startswith("No timesheets")


def test_switched_off_actions(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    before = api.get("/invoices").json()
    cases = [(f"Record a payment of 1000 on {no} by UPI", "Recording a payment", "/sales/invoices"),
             ("check mail now", "Checking mail", "/sales/bill-from-timesheets"),
             ("take the file from email", "Taking a file from email", "/sales/bill-from-timesheets"),
             ("i want to add customer", "Adding a customer", "/sales/customers")]
    for q, head, href in cases:
        r = ask(api, q)
        assert r["intent"] == "action_request", (q, r["intent"])
        assert r["reply"]["text"].startswith(head) and "switched off" in r["reply"]["text"], (q, r["reply"]["text"])
        assert any(b.get("href") == href for b in r["reply"]["buttons"]), q
        assert "pending_action" not in r["state"] and "form" not in r["state"]
    r = ask(api, f"Record a payment of 1000 on {no} by UPI")
    assert any(b.get("href") == f"/sales/invoices/{w['plain_invoice']['id']}" for b in r["reply"]["buttons"])
    # buttons for them (e.g. from an old reply) say the same
    r = ask(api, button={"intent": "action_payment", "slots": {"invoice": no}})
    assert "switched off" in r["reply"]["text"]
    # a half-filled customer form from before is dropped; the message is answered normally
    r = ask(api, "overdue invoices", state={"form": {"kind": "create_customer", "data": {}, "field": "name"}})
    assert r["intent"] == "overdue_invoices"
    assert api.get("/invoices").json() == before
    # what still works
    assert ask(api, f"{no} ki pdf")["intent"] == "invoice_pdf"
    assert ask(api, "what came in by email")["intent"] == "email_intake"
    assert ask(api, "payments received this month")["intent"] == "payments_received"


def test_old_preview_of_switched_off_action_is_not_run(api, monkeypatch):
    from app.assistant import actions
    from test_assistant_actions import confirm_button
    w = world(api)
    p = w["plain_invoice"]
    monkeypatch.setattr(actions, "OFF", set())
    r = ask(api, f"Record a payment of 500 on {p['invoice_number']} by UPI")
    btn = confirm_button(r["reply"])
    monkeypatch.setattr(actions, "OFF", {"payment"})
    before = api.get(f"/invoices/{p['id']}").json()["amount_due"]
    r = ask(api, button=btn["ask"], state=r["state"])
    assert "switched off" in r["reply"]["text"]
    assert api.get(f"/invoices/{p['id']}").json()["amount_due"] == before
