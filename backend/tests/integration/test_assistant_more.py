"""Chat: dashboard numbers, AI billing status, invoice PDF, adding a customer."""
from test_assistant import ask, world
from test_assistant_actions import all_on, confirm_button


def test_dashboard_numbers(api):
    world(api)
    dash = api.get("/dashboard/net-income").json()
    for q in ("dashboard numbers", "profit kitna hua", "cash flow kitna hai", "how is my business doing", "kharcha kitna hua"):
        r = ask(api, q)
        assert r["intent"] == "dashboard_numbers", (q, r["intent"])
    r = ask(api, "profit kitna hua")
    assert r["reply"]["text"].startswith("Net income this financial year")
    assert r["reply"]["buttons"][0]["href"] == "/"
    net = next(i for i in r["reply"]["items"] if i["title"] == "This financial year")
    assert f"{float(dash['current']['net_income']):,.2f}" in net["right"]
    r = ask(api, "cash flow kitna hai")
    assert r["reply"]["text"].startswith("Cash flow for the last 12 months")
    owed = next(i for i in ask(api, "dashboard numbers")["reply"]["items"] if i["title"] == "Customers owe you")
    assert "4,000.00" in owed["right"]


def test_ai_billing_status(api):
    world(api)
    for q in ("ai billing status", "ai billing on hai kya", "ai billing kab chala"):
        r = ask(api, q)
        assert r["intent"] == "ai_billing_status", (q, r["intent"])
    t = r["reply"]["text"]
    assert "AI billing is **on**" in t and "Last run" in t and "waiting for your approval" in t
    assert any(i["title"].startswith("INV-") for i in r["reply"]["items"])
    api.post("/ai-billing/switch", json={"enabled": False})
    r = ask(api, "ai billing status")
    assert "**off**" in r["reply"]["text"] and any(b.get("ask", {}).get("intent") == "help" for b in r["reply"]["buttons"])


def test_invoice_pdf(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"{no} ki pdf bhejo")
    assert r["intent"] == "invoice_pdf"
    b = next(b for b in r["reply"]["buttons"] if b.get("download"))
    assert b["download"]["filename"] == f"{no}.pdf" and "Send By Email" in r["reply"]["text"]
    pdf = api.get(b["download"]["path"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    r = ask(api, f"pdf of {no}")
    assert r["intent"] == "invoice_pdf" and "Send By Email" not in r["reply"]["text"]
    r = ask(api, "invoice pdf")  # which one?
    assert r["intent"] == "invoice_pdf" and "Which invoice" in r["reply"]["text"]
    # invoice details also offer the PDF
    r = ask(api, f"{no} ka status")
    assert any(b.get("download") for b in r["reply"]["buttons"])


def test_expenses_breakdown(api):
    world(api)
    r = ask(api, "tell me expenses breakdown for current fiscal year")
    assert r["intent"] == "dashboard_numbers"
    assert r["reply"]["text"].startswith("Expenses for this financial year") and "nothing to break down" in r["reply"]["text"]


def skip(api, state):
    return ask(api, button={"intent": "form_skip", "slots": {}}, state=state)


def test_add_customer_asks_like_the_form(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    world(api)
    r = ask(api, "i want to add customer")
    assert r["intent"] == "action_create_customer" and "name" in r["reply"]["text"]
    assert [b["label"] for b in r["reply"]["buttons"]] == ["Cancel"]  # the name can't be skipped
    r = ask(api, "Softcom Systems, Inc.", state=r["state"])  # already a customer
    assert "already a customer" in r["reply"]["text"]
    r = ask(api, "Acme Corp", state=r["state"])
    assert "Company" in r["reply"]["text"] and [b["label"] for b in r["reply"]["buttons"]] == ["Skip", "Cancel"]
    r = skip(api, r["state"])
    assert "Email" in r["reply"]["text"]
    r = ask(api, "not an email", state=r["state"])
    assert "doesn't look like an email" in r["reply"]["text"]
    r = ask(api, "billing@acme.example", state=r["state"])
    assert "Phone" in r["reply"]["text"]
    r = ask(api, "nahi", state=r["state"])  # = skip, not cancel
    assert "Billing address" in r["reply"]["text"]
    r = ask(api, "12 MG Road, Pune", state=r["state"])
    assert "Add customer Acme Corp?" in r["reply"]["text"]
    shown = {i["title"]: i["right"] for i in r["reply"]["items"]}
    assert shown == {"Name": "Acme Corp", "Company": "—", "Email": "billing@acme.example", "Phone": "—",
                     "Billing address": "12 MG Road, Pune"}
    assert not any(c["name"] == "Acme Corp" for c in api.get("/customers").json())
    r2 = ask(api, "haan", state=r["state"])
    assert r2["reply"]["text"].startswith("Done")
    c = next(c for c in api.get("/customers").json() if c["name"] == "Acme Corp")
    assert c["email"] == "billing@acme.example" and c["billing_address"] == "12 MG Road, Pune" and c["phone"] is None


def test_add_customer_keeps_what_was_typed(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    world(api)
    r = ask(api, "add customer Zenith Labs, email ap@zenith.example")
    assert "Company" in r["reply"]["text"]  # name + email already known
    r = skip(api, r["state"])
    assert "Phone" in r["reply"]["text"]
    r = ask(api, "+91 98765 43210", state=r["state"])
    r = skip(api, r["state"])
    shown = {i["title"]: i["right"] for i in r["reply"]["items"]}
    assert shown["Name"] == "Zenith Labs" and shown["Email"] == "ap@zenith.example" and shown["Phone"] == "+91 98765 43210"
    r = ask(api, "Zenith Labs naam ka customer banao")
    assert "Company" in r["reply"]["text"]
    r2 = ask(api, "cancel", state=r["state"])
    assert "didn't add anything" in r2["reply"]["text"]
    assert not any(c["name"] == "Zenith Labs" for c in api.get("/customers").json())
    r = ask(api, "add customer acme")  # questions about customers are still questions
    assert ask(api, "how to add a customer")["intent"] != "action_create_customer"
    assert ask(api, "kitne customers hai")["intent"] == "customer_details"


def test_expenses_breakdown_by_vendor(api):
    from datetime import date, timedelta
    world(api)
    for name, amt in (("AWS India", "3000"), ("WeWork", "1000")):
        v = api.post("/vendors", json={"name": name}).json()
        b = api.post("/bills", json={"vendor_id": v["id"], "issue_date": date.today().isoformat(),
                                     "due_date": (date.today() + timedelta(days=30)).isoformat(),
                                     "line_items": [{"description": "Services", "quantity": "1", "unit_price": amt}]})
        assert b.status_code in (200, 201), b.text
        assert api.post(f"/bills/{b.json()['id']}/status", json={"status": "unpaid"}).status_code == 200
    r = ask(api, "expenses breakdown")
    assert r["reply"]["text"].startswith("Expenses for this financial year") and "4,000.00" in r["reply"]["text"]
    assert [i["title"] for i in r["reply"]["items"]] == ["AWS India", "WeWork"]
    assert r["reply"]["items"][0]["subtitle"].startswith("75%")


def test_dashboard_answers_what_was_asked(api):
    world(api)
    cases = [
        ("give me profit loss", "Profit & loss for the last 12 months"),
        ("p&l last 12 months", "Profit & loss for the last 12 months"),
        ("profit and loss for this fiscal year", "Profit & loss for this financial year"),
        ("profit and loss for last fiscal year", "Profit & loss for last financial year"),
        ("cash flow kitna hai", "Cash flow for the last 12 months"),
        ("cash flow this fiscal year", "Cash flow for this financial year"),
        ("net income", "Net income this financial year"),
        ("net income this quarter", "Net income this quarter"),
        ("is mahine ka profit", "Net income this month"),
        ("pichle saal ka profit", "Net income this financial year"),
        ("expense breakdown for this fiscal year", "Expenses for this financial year"),
        ("expenses last fiscal year", "Expenses for last financial year"),
        ("how much do i owe", "Customers owe you"),
        ("payable and owing", "Customers owe you"),
        ("how is my business doing", "Net income this financial year"),
    ]
    for q, head in cases:
        r = ask(api, q)
        assert r["intent"] == "dashboard_numbers", (q, r["intent"])
        assert r["reply"]["text"].startswith(head), (q, r["reply"]["text"][:90])
    r = ask(api, "how much do i owe")
    assert any(i["title"].startswith("Owed to you") for i in r["reply"]["items"])
    r = ask(api, "net income this quarter")
    assert [i["title"] for i in r["reply"]["items"]] == ["This quarter", "Last quarter"]
    r = ask(api, "how is my business doing")  # the overview: every card
    assert len(r["reply"]["items"]) >= 5
