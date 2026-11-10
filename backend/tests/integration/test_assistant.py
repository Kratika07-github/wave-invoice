"""Chat assistant (Phase 1, no LLM): intents, answers from data, follow-ups,
buttons, help, "didn't understand", and business isolation."""
from datetime import date, timedelta
from pathlib import Path

from test_ai_billing import OUT, brightline, status, ts_upload
from assistant_testset import CASES
from assistant_heldout import HELDOUT
from assistant_heldout2 import HELDOUT2

HERE = Path(__file__).parent / "files"


def world(api):
    """Brightline (Arjun + Kavya, combined), Softcom (Priya), PCB Apps (Jamal):
    AI invoices waiting for approval; Neha's timesheet has no customer; and a
    hand-made Plain Co invoice that is overdue and partly paid."""
    brightline(api)
    sc = api.customer("Softcom Systems, Inc.")
    api.post(f"/customers/{sc}/documents", files=[("files", ("Dwellfox LLC_Priya Nair_PO.pdf", (OUT / "Dwellfox LLC_Priya Nair_PO.pdf").read_bytes()))])
    pcb = api.customer("PCB Apps, LLC")
    for n in ("PCB_MSA.pdf", "PCB_WO_Jamal.pdf"):
        api.post(f"/customers/{pcb}/documents", files=[("files", (n, (HERE / n).read_bytes()))])
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx",
              "Timesheet_Priya_Nair_Oct2026.xlsx", "Timesheet_Neha_Gupta_Oct2026.xlsx", "Timesheet_Jamal_Zaidi_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    plain = api.customer("Plain Co")
    old = (date.today() - timedelta(days=40)).isoformat()
    due = (date.today() - timedelta(days=10)).isoformat()
    inv = api.invoice(plain, issue_date=old, due_date=due, lines=[{"name": "Support", "quantity": "1", "unit_price": "5000"}])
    assert api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"}).status_code == 200
    r = api.post(f"/invoices/{inv['id']}/payments", json={"amount": "1000", "method": "upi"})
    assert r.status_code in (200, 201), r.text
    return {"plain_invoice": inv, "softcom": sc, "pcb": pcb, "plain": plain}


def ask(api, message=None, state=None, button=None):
    body = {"state": state or {}}
    if message is not None:
        body["message"] = message
    if button is not None:
        body["ask"] = button
    r = api.post("/assistant/ask", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _accuracy(api, cases, label, need):
    wrong = []
    for q, want in cases:
        res = ask(api, q)
        got = res["intent"] if res["level"] == 1 or (res["intent"] or "").startswith("action_") else None
        # a "which customer / which person?" question still counts as understood
        if res["level"] == 3 and res["intent"] and not res["intent"].startswith("action_"):
            got = res["intent"]
        ok = got in want if isinstance(want, tuple) else got == want
        if not ok:
            wrong.append((q, want, res["intent"], res["level"], res["reply"]["text"][:80]))
    total = len(cases)
    print(f"\n{label} accuracy: {total - len(wrong)}/{total} = {100 * (total - len(wrong)) / total:.1f}%")
    for w in wrong:
        print("  MISS", w)
    assert (total - len(wrong)) / total >= need, wrong


def test_testset_accuracy(api):
    world(api)
    _accuracy(api, CASES, "Test set", 0.95)


def test_heldout_accuracy(api):
    world(api)
    _accuracy(api, HELDOUT, "Held-out", 0.8)


def test_heldout2_accuracy(api):
    world(api)
    _accuracy(api, HELDOUT2, "Held-out 2", 0.0)  # reported, not enforced


def test_answers_come_from_the_data(api):
    w = world(api)
    plain_no = w["plain_invoice"]["invoice_number"]
    r = ask(api, "overdue invoices")
    assert r["intent"] == "overdue_invoices" and [i["title"] for i in r["reply"]["items"]] == [plain_no]
    assert r["reply"]["items"][0]["tag"]["tone"] == "red" and r["reply"]["items"][0]["tag"]["text"].endswith("overdue")
    assert "4,000.00" in r["reply"]["text"]  # 5000 - 1000 paid
    r = ask(api, "invoices waiting for approval")
    assert r["intent"] == "approval_pending" and len(r["reply"]["items"]) == 3
    assert all(i["href"].startswith("/sales/invoices/") for i in r["reply"]["items"])
    r = ask(api, "priya ka rate kya hai")
    assert r["intent"] == "consultant_rate" and "Softcom" in r["reply"]["items"][0]["subtitle"]
    r = ask(api, "kitna paisa aana baaki hai")
    assert r["intent"] == "receivables" and "4,000.00" in r["reply"]["text"]
    r = ask(api, "payments received")
    assert r["intent"] == "payments_received" and "1,000.00" in r["reply"]["text"]
    r = ask(api, "kaunsi timesheet atki hai")
    assert r["intent"] == "timesheets_need_input" and any("Neha" in i["title"] for i in r["reply"]["items"])
    r = ask(api, "neha ka bill kyun nahi bana")
    assert r["intent"] == "why_not_billed" and "customer" in r["reply"]["items"][0]["subtitle"].lower()
    r = ask(api, "arjun ka bill bana kya")
    assert r["intent"] == "why_not_billed" and r["reply"]["items"][0]["subtitle"].startswith("Billed on INV-")
    r = ask(api, "how many hours did arjun work")
    assert r["intent"] == "hours_worked" and r["reply"]["items"][0]["right"] == "176 hrs + 6 OT"
    r = ask(api, "pcb apps ke payment terms")
    assert r["intent"] == "customer_terms" and "Net 30" in r["reply"]["text"] and "combined" in r["reply"]["text"]


def test_documents(api):
    w = world(api)
    r = ask(api, "tell me which documents are present")
    assert r["intent"] == "documents" and r["level"] == 1
    items = r["reply"]["items"]
    assert len(items) >= 8 and all(i["tag"]["text"] for i in items)  # contract files + 5 timesheets
    assert "5 timesheets" in r["reply"]["text"]
    neha = next(i for i in items if "Neha" in i["title"])
    assert neha["tag"]["text"] == "No customer yet" and neha["href"] == "/sales/documents"
    r = ask(api, "softcom ke documents")
    assert r["intent"] == "documents" and all("Softcom" not in i["subtitle"] for i in r["reply"]["items"])
    assert r["reply"]["buttons"][0]["href"] == f"/sales/customers/{w['softcom']}?tab=documents"
    r = ask(api, "kaunse PO upload hue")
    assert r["intent"] == "documents" and r["reply"]["items"]
    assert all(not i["subtitle"].startswith("Timesheet") for i in r["reply"]["items"])
    r = ask(api, "INV-0001 ke documents")
    assert r["intent"] == "invoice_sources"
    r = ask(api, button={"intent": "documents", "slots": {}, })
    assert r["intent"] == "documents"


def test_draft_and_restored_match_the_invoice_tabs(api):
    w = world(api)
    r = ask(api, "invoices in draft")
    assert r["intent"] == "invoice_list" and r["reply"]["items"]  # AI invoices waiting for approval are drafts too
    assert all(i["tag"]["text"] == "To approve" for i in r["reply"]["items"])
    assert ask(api, "how many invoices are there in draft")["reply"]["text"] == r["reply"]["text"]
    assert "No restored" in ask(api, "how many are restored")["reply"]["text"]
    inv = api.invoice(w["plain"])
    assert api.delete(f"/invoices/{inv['id']}").status_code == 204
    assert api.post(f"/invoices/{inv['id']}/restore").status_code == 200
    r = ask(api, "how many are restored")
    assert r["intent"] == "invoice_list" and [i["title"] for i in r["reply"]["items"]] == [inv["invoice_number"]]
    assert r["reply"]["text"].startswith("1 restored invoice")
    r = ask(api, "how many invoices are there in archived")
    assert r["intent"] == "archived_invoices"
    r = ask(api, "how does restore work")
    assert r["intent"] == "help"


def test_invoice_page_filters_work_in_chat(api):
    """Every filter on the Invoices page can be asked in chat: customer, status, tab,
    one day, a date range, today / this week, month, and search by consultant, PO or amount."""
    from datetime import date, timedelta
    w = world(api)
    today = date.today()
    t = lambda q: ask(api, q)["reply"]
    titles = lambda q: [i["title"] for i in t(q)["items"]]
    ai = set(titles("draft invoices"))
    assert len(ai) == 3
    # one day only / a range / today / this week (issue date, like the date filter)
    d = today.strftime("%-d %b").lower()
    assert set(titles(f"{d} ki invoices")) == ai and "on " in t(f"{d} ki invoices")["text"]
    old_day = (today - timedelta(days=40)).strftime("%-d %b").lower()
    assert titles(f"{old_day} ki invoices") == [w["plain_invoice"]["invoice_number"]]
    start = (today - timedelta(days=45)).strftime("%-d %b").lower()
    end = (today - timedelta(days=30)).strftime("%-d %b").lower()
    assert titles(f"{start} se {end} tak ki invoices") == [w["plain_invoice"]["invoice_number"]]
    assert titles(f"invoices from {start} to {end}") == [w["plain_invoice"]["invoice_number"]]
    assert set(titles("aaj ki invoices")) == ai
    assert w["plain_invoice"]["invoice_number"] not in titles("aaj ki invoices")
    # search: PO number, amount, consultant
    assert titles("PO-SS-2026-118 wali invoice") == ["INV-0002"] or len(titles("PO-SS-2026-118 wali invoice")) == 1
    assert titles("5000 wali invoice") == [w["plain_invoice"]["invoice_number"]]
    assert "Priya" in t("priya ki invoices")["text"]
    # combined filters
    r = t("plain co ki overdue invoices")
    assert [i["title"] for i in r["items"]] == [w["plain_invoice"]["invoice_number"]]
    assert "No paid invoices for Softcom" in t("softcom ki paid invoices")["text"]
    assert titles(f"plain co ki {old_day} ki invoices") == [w["plain_invoice"]["invoice_number"]]


def test_explain_one_document(api):
    world(api)
    r = ask(api, "explain me what is there in dwellfox llc_priya nair_po document")
    t = r["reply"]["text"]
    print(t, r["reply"]["items"])
    assert r["intent"] == "document_detail" and r["level"] == 1
    assert t.startswith("**Dwellfox LLC_Priya Nair_PO.pdf**") and "Softcom" in t
    assert "PO number:" in t and "Priya" in " ".join(i["title"] for i in r["reply"]["items"])
    priya = r["reply"]["items"][0]["subtitle"]
    assert "client Northwind Health Systems" in priya and "from " in priya and "…" not in priya
    assert "Signed on" not in t
    r = ask(api, "priya nair timesheet mein kya hai")
    assert r["intent"] == "document_detail" and "Timesheet_Priya_Nair" in r["reply"]["text"]
    assert any("hrs" in i["right"] for i in r["reply"]["items"])
    # not named clearly: asks which one
    r = ask(api, "explain the document")
    assert r["level"] == 3 and r["reply"]["text"] == "Which document?" and r["reply"]["buttons"]
    r2 = ask(api, button=r["reply"]["buttons"][0]["ask"])
    assert r2["intent"] == "document_detail" and r2["reply"]["text"].startswith("**")
    # the list question still lists
    assert ask(api, "softcom ke documents")["intent"] == "documents"
    assert ask(api, "kavya ki timesheet aayi kya")["intent"] != "document_detail"


def test_customers(api):
    w = world(api)
    r = ask(api, "tell me about customer details")
    assert r["intent"] == "customer_details" and r["level"] == 1
    names = [i["title"] for i in r["reply"]["items"]]
    assert set(names) >= {"Softcom Systems, Inc.", "PCB Apps, LLC", "Plain Co"}
    plain = next(i for i in r["reply"]["items"] if i["title"] == "Plain Co")
    assert plain["right"] == "₹4,000.00" and plain["tag"]["text"] == "Overdue"  # 5000 - 1000 paid, late
    assert plain["href"] == f"/sales/customers/{w['plain']}"
    r = ask(api, "plain co ki details")
    t = r["reply"]["text"]
    assert r["intent"] == "customer_details" and t.startswith("**Plain Co**")
    assert "1 open" in t and "₹4,000.00" in t and "overdue" in t
    labels = [b["label"] for b in r["reply"]["buttons"]]
    assert labels[:3] == ["Their invoices", "Their payment terms", "Their documents"]
    r2 = ask(api, button=r["reply"]["buttons"][2]["ask"])  # Their documents
    assert r2["intent"] == "documents" and "Plain Co" in r2["reply"]["text"]
    r = ask(api, "softcom ki details")
    assert "Documents: 1 timesheet, 1 PO" in r["reply"]["text"]
    assert "1 waiting for approval" in r["reply"]["text"]  # the AI invoice, not "all paid"
    r2 = ask(api, "aur uske payment terms?", r["state"])
    assert r2["intent"] == "customer_terms" and "Softcom" in r2["reply"]["text"]


def test_follow_ups_use_the_conversation(api):
    world(api)
    r = ask(api, "softcom ki invoices")
    assert r["intent"] == "invoice_list" and r["state"]["customer"].startswith("Softcom")
    r2 = ask(api, "aur uske payment terms?", r["state"])
    assert r2["intent"] == "customer_terms" and "Softcom" in r2["reply"]["text"]
    r = ask(api, "priya ka rate kya hai")
    r2 = ask(api, "aur arjun ka?", r["state"])
    assert r2["intent"] == "consultant_rate" and "Arjun" in r2["reply"]["text"]
    r = ask(api, "october ki timesheets")
    r2 = ask(api, "aur november ki?", r["state"])
    assert r2["intent"] == "timesheets_received" and r2["state"]["month"][1] == 11
    r = ask(api, "INV-0001")
    assert r["intent"] == "invoice_detail"
    r2 = ask(api, "ye kahan se bani", r["state"])
    assert r2["intent"] == "invoice_sources" and "INV-0001" in r2["reply"]["text"]


def test_buttons_run_intents_without_typing(api):
    world(api)
    r = ask(api, button={"intent": "overdue_invoices", "slots": {}})
    assert r["intent"] == "overdue_invoices" and r["level"] == 1
    r = ask(api, button={"intent": "help", "slots": {"topic": "reject"}})
    assert r["intent"] == "help" and "Archive" in r["reply"]["text"]
    r = ask(api, button={"intent": "small_talk", "slots": {}})
    assert r["reply"]["buttons"]  # the main menu
    r = ask(api, button={"intent": "help", "slots": {}})  # the "Guides" button
    guides = [g for grp in r["reply"]["guides"] for g in grp["items"]]
    assert r["intent"] == "help" and len(r["reply"]["guides"]) == 3 and len(guides) == 8
    for g in guides:  # every guide opens a real help topic
        r2 = ask(api, button=g["ask"])
        assert r2["intent"] == "help" and r2["reply"]["text"].startswith(f"**{g['title']}**")


def test_asks_when_something_is_missing(api):
    world(api)
    r = ask(api, "rate kya hai")
    assert r["level"] == 3 and r["intent"] == "consultant_rate" and r["reply"]["text"] == "Which consultant?"
    pick = r["reply"]["buttons"][0]["ask"]
    r2 = ask(api, button=pick)
    assert r2["intent"] == "consultant_rate" and r2["level"] == 1
    r = ask(api, "payment terms")
    assert r["reply"]["text"] == "Which customer?"


def test_not_understood_and_out_of_scope(api):
    world(api)
    r = ask(api, "aaj mausam kaisa hai")
    assert r["level"] == 3 and "only help with this app" in r["reply"]["text"]
    assert r["reply"]["buttons"] == []  # the main menu only shows on the welcome screen
    r = ask(api, "thanks")
    assert r["intent"] == "small_talk" and r["reply"]["buttons"] == []
    r = ask(api, "asdf qwerty")
    assert r["level"] == 3 and r["reply"]["buttons"] == []
    r2 = ask(api, "zzz xxx", r["state"])  # twice in a row: main menu
    assert r2["level"] == 3 and len(r2["reply"]["buttons"]) >= 4
    r = ask(api, "INV-0001 bhej do")  # not something chat can do: how to do it in the app, that invoice first
    assert r["intent"] in ("action_request", "help") and r["reply"]["buttons"][0]["href"].startswith("/sales/invoices/")


def test_other_business_data_is_never_shown(client, api):
    from conftest import Api
    w = world(api)
    other = Api(client)
    other.customer("Other Co")
    # a state pointing at the first business's customer must not leak anything
    r = ask(other, "invoices", {"intent": "invoice_list", "customer_id": w["softcom"], "customer": "Softcom Systems, Inc."})
    assert r["reply"]["items"] == []
    r = ask(other, button={"intent": "invoice_list", "slots": {"customer_id": w["softcom"]}})
    assert r["reply"]["items"] == []
    r = ask(other, "INV-0001")
    assert "couldn't find" in r["reply"]["text"]
    # and nobody can ask without logging in
    assert client.post(f"/api/businesses/{api.biz}/assistant/ask", json={"message": "hi"}).status_code == 401
    assert other.c.post(f"/api/businesses/{api.biz}/assistant/ask", json={"message": "hi"}, headers=other.h).status_code == 404


def test_read_only(api):
    world(api)
    before = api.get("/invoices").json()
    for q, _ in CASES[:60]:
        ask(api, q)
    assert api.get("/invoices").json() == before
