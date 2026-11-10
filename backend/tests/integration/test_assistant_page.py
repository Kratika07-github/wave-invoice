"""Chat Phase 4: the chat knows the page that's open (invoice / customer)."""
import uuid

from test_assistant import world
from test_assistant_actions import all_on, confirm_button, to_approve


def say(api, message=None, page=None, state=None, button=None):
    body = {"state": state or {}}
    if message is not None:
        body["message"] = message
    if button is not None:
        body["ask"] = button
    if page is not None:
        body["page"] = page
    r = api.post("/assistant/ask", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_invoice_page_questions(api):
    w = world(api)
    inv = w["plain_invoice"]
    no, page = inv["invoice_number"], f"/sales/invoices/{inv['id']}"
    r = say(api, "iski pdf do", page)
    assert r["intent"] == "invoice_pdf" and any(b.get("download") for b in r["reply"]["buttons"])
    assert r["state"]["page"] == page and r["state"]["page_invoice"] == no
    r = say(api, "ye kab due hai", page, r["state"])
    assert r["intent"] == "invoice_detail" and no in r["reply"]["text"]
    r = say(api, "is invoice ke documents", page, r["state"])
    assert r["intent"] == "invoice_sources"
    # the edit page counts too
    r = say(api, "iska status kya hai", page + "/edit")
    assert r["intent"] == "invoice_detail" and no in r["reply"]["text"]


def test_invoice_page_does_not_hijack_other_questions(api):
    w = world(api)
    page = f"/sales/invoices/{w['plain_invoice']['id']}"
    r = say(api, "overdue invoices", page)
    assert r["intent"] == "overdue_invoices" and len(r["reply"]["items"]) >= 1
    r = say(api, "this month payments received", page)
    assert r["intent"] == "payments_received"
    r = say(api, "ye sab invoices dikhao", page)
    assert r["intent"] != "invoice_detail"


def test_chat_moves_on_then_page_change(api):
    w = world(api)
    plain_no = w["plain_invoice"]["invoice_number"]
    other = to_approve(api)[0]
    r = say(api, "hello", f"/sales/invoices/{w['plain_invoice']['id']}")
    r = say(api, f"{other['invoice_number']} dikhao", f"/sales/invoices/{w['plain_invoice']['id']}", r["state"])
    assert r["state"]["invoice"] == other["invoice_number"]
    # same page, chat moved on: "iski pdf" is the invoice just talked about
    r = say(api, "iski pdf", f"/sales/invoices/{w['plain_invoice']['id']}", r["state"])
    assert other["invoice_number"] in r["reply"]["text"] and plain_no not in r["reply"]["text"]
    # back to the list page: the page's invoice is forgotten (the chat's own one stays)
    r = say(api, "hello", "/sales/invoices", r["state"])
    assert "page_invoice" not in r["state"] and r["state"].get("invoice") == other["invoice_number"]
    # open the plain invoice again: it's the one now
    r = say(api, "iski pdf", f"/sales/invoices/{w['plain_invoice']['id']}", r["state"])
    assert plain_no in r["reply"]["text"]


def test_invoice_page_actions(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    w = world(api)
    inv = to_approve(api)[0]
    page = f"/sales/invoices/{inv['id']}"
    r = say(api, "isko approve kar do", page)
    assert r["intent"] == "action_approve" and inv["invoice_number"] in r["reply"]["text"]
    assert r["reply"]["items"][0]["title"] == inv["invoice_number"]
    r = say(api, "approve kar do", page)  # no "this", still the open invoice
    assert r["reply"]["items"][0]["title"] == inv["invoice_number"] and len(r["reply"]["items"]) == 1
    # payment on the plain invoice page
    p = w["plain_invoice"]
    r = say(api, "record payment of 500 by upi", f"/sales/invoices/{p['id']}")
    assert r["intent"] == "action_payment" and p["invoice_number"] in r["reply"]["text"] and "500" in r["reply"]["text"]
    before = api.get(f"/invoices/{p['id']}").json()
    r = say(api, button=confirm_button(r["reply"])["ask"], page=f"/sales/invoices/{p['id']}", state=r["state"])
    assert r["reply"].get("changed")
    after = api.get(f"/invoices/{p['id']}").json()
    assert float(after["amount_due"]) == float(before["amount_due"]) - 500
    # "approve all" on an invoice page is still about all of them
    r = say(api, "approve all ready invoices", page)
    assert r["intent"] == "action_approve" and len(r["reply"]["items"]) >= 1


def test_customer_page(api):
    w = world(api)
    page = f"/sales/customers/{w['plain']}"
    r = say(api, "is customer ki invoices", page)
    assert r["intent"] == "invoice_list" and "Plain Co" in r["reply"]["text"]
    r = say(api, "payment terms kya hai", page)
    assert r["intent"] == "customer_terms" and "Plain Co" in r["reply"]["text"]
    r = say(api, "overdue invoices", page)  # not "this customer": all of them
    assert r["intent"] == "overdue_invoices"


def test_page_is_checked_against_the_business(api):
    world(api)
    r = say(api, "iski pdf", f"/sales/invoices/{uuid.uuid4()}")
    assert "page_invoice" not in r["state"] and r["intent"] == "invoice_pdf" and "Which invoice" in r["reply"]["text"]
    r = say(api, "is customer ki invoices", f"/sales/customers/{uuid.uuid4()}")
    assert "page_customer" not in r["state"]
    r = say(api, "hello", "/sales/invoices/not-a-uuid")
    assert r["state"]["page"] == "/sales/invoices/not-a-uuid" and "page_invoice" not in r["state"]


def test_log_report(api, capsys):
    import importlib.util
    from pathlib import Path

    import app
    world(api)
    for q in ("overdue invoices", "blorp the zingers", "blorp the zingers", "is customer ki invoices"):
        say(api, q)
    path = Path(app.__file__).resolve().parents[1] / "scripts" / "assistant_log_report.py"
    spec = importlib.util.spec_from_file_location("assistant_log_report", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main()
    out = capsys.readouterr().out
    assert "typed questions" in out and "NOT UNDERSTOOD" in out
    line = next(l for l in out.splitlines() if "blorp the zingers" in l)
    assert int(line.split("|")[0]) >= 2
