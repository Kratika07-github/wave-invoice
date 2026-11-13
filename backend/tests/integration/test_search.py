"""Search box in the top bar: customers, invoices, estimates and documents."""


def s(api, q):
    r = api.get("/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


def test_search_finds_everything_for_a_customer(api):
    ns = api.customer("Northstar Digital Systems Inc.", email="ap@northstardigital.example")
    other = api.customer("Softcom Systems, Inc.")
    inv = api.invoice(ns, po_number="NS-PO-2291")
    api.invoice(other)
    r = api.post("/estimates", json={"customer_id": ns, "issue_date": "2026-11-01", "expiry_date": "2026-12-01",
                                      "line_items": [{"name": "Dev", "quantity": "1", "unit_price": "10"}]})
    assert r.status_code == 201, r.text
    api.upload(ns, "PCB_MSA.pdf")
    out = s(api, "north")
    assert [c["name"] for c in out["customers"]] == ["Northstar Digital Systems Inc."]
    assert out["customers"][0]["url"] == f"/sales/customers/{ns}"
    assert [i["number"] for i in out["invoices"]] == [inv["invoice_number"]]
    assert out["invoices"][0]["url"] == f"/sales/invoices/{inv['id']}" and out["invoices"][0]["po_number"] == "NS-PO-2291"
    assert len(out["estimates"]) == 1 and out["estimates"][0]["url"].startswith("/sales/estimates/")
    assert [d["filename"] for d in out["documents"]] == ["PCB_MSA.pdf"]
    assert out["documents"][0]["url"] == f"/sales/customers/{ns}?tab=documents"
    # by email, invoice number digits, PO number, file name
    assert s(api, "northstardigital")["customers"][0]["id"] == ns
    num = inv["invoice_number"]
    assert [i["number"] for i in s(api, num[-3:])["invoices"]][0] == num
    assert s(api, "ns-po-2291")["invoices"][0]["id"] == inv["id"]
    assert s(api, "PCB_MSA")["documents"][0]["filename"] == "PCB_MSA.pdf"


def test_search_void_archived_and_nothing(api):
    c = api.customer("Brightline Technologies Inc.")
    i = api.invoice(c)
    api.post(f"/invoices/{i['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{i['id']}/void", json={"reason": "duplicate"})
    d = api.invoice(c)
    api.delete(f"/invoices/{d['id']}")  # a deleted draft: found, opens in the Archive
    api.post(f"/customers/{c}/archive")
    out = s(api, "brightline")
    assert out["customers"][0]["archived"] is True
    got = {x["id"]: (x["status"], x["void_reason"], x["url"]) for x in out["invoices"]}
    assert got[i["id"]] == ("void", "Duplicate invoice", f"/sales/invoices/{i['id']}")
    assert got[d["id"]] == ("archived", None, f"/sales/invoices?tab=archive&q={d['invoice_number']}")
    none = s(api, "xyzcorp")
    assert none["customers"] == none["invoices"] == none["estimates"] == none["documents"] == []
    assert s(api, "b")["customers"] == []  # too short
    assert s(api, "100%_")["invoices"] == []  # wildcards are plain text


def test_search_only_this_business(api, client):
    from conftest import Api
    api.customer("Northstar Digital Systems Inc.")
    other = Api(client, email="someone.else@example.com")
    assert other.get("/search", params={"q": "north"}).json()["customers"] == []


def test_consultants_payments_timesheets_and_approvals(api, monkeypatch):
    import fake_llm
    from fake_llm import F
    from test_customer_from_documents import PO, PO_TEXT, upload

    c = api.customer("Brightline Technologies Inc.")
    upload(api, monkeypatch, {"BL_PO.pdf": (PO_TEXT, PO)})  # filed under Brightline by its bill-to
    out = s(api, "arjun")
    [p] = out["consultants"]
    assert p["name"] == "Arjun Mehta" and p["url"] == f"/sales/customers/{c}?tab=documents"
    assert "USD 72.00/hr" in p["sub"] and "PO of Brightline Technologies Inc." in p["sub"]
    assert s(api, "mehta arjun")["consultants"][0]["name"] == "Arjun Mehta"  # words in any order

    # payments: by reference and by amount
    inv = api.invoice(c)
    api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"})
    r = api.post(f"/invoices/{inv['id']}/payments", json={"amount": "250", "method": "bank_transfer", "reference": "UTR 99887766"})
    assert r.status_code in (200, 201), r.text
    [pm] = s(api, "99887766")["payments"]
    assert pm["invoice_number"] == inv["invoice_number"] and pm["url"] == f"/sales/invoices/{inv['id']}"
    assert s(api, "250.00")["payments"][0]["id"] == pm["id"]
    assert s(api, "$250")["payments"][0]["id"] == pm["id"]
    assert s(api, "251")["payments"] == []

    # timesheets: person + month
    ts = {"document_type": F("timesheet", "TIMESHEET"),
          "timesheets": [{"name": F("Kavya Rao", "Kavya Rao"), "period_start": F("2026-10-01", "01/10/2026"),
                          "period_end": F("2026-10-31", "31/10/2026"), "regular_hours": F(168, "168")}]}
    monkeypatch.setitem(fake_llm.REPLIES, "Timesheet_Kavya.pdf", ts)
    from test_customer_from_documents import pdf
    r = api.post("/document-inbox", files=[("files", ("Timesheet_Kavya.pdf", pdf("TIMESHEET", "Kavya Rao 01/10/2026 - 31/10/2026 168")))])
    assert r.status_code == 201, r.text
    hits = s(api, "kavya oct")["timesheets"]
    assert [h["filename"] for h in hits] == ["Timesheet_Kavya.pdf"] and "Oct 2026" in hits[0]["sub"]
    assert hits[0]["url"] == "/sales/bill-from-timesheets"
    assert s(api, "kavya nov")["timesheets"] == []

    # approvals
    assert s(api, "approval")["awaiting_approval"] == 0
    ai = api.invoice(c)
    import uuid as _uuid
    from app.db.session import SessionLocal
    from app.models.invoice import Invoice
    db = SessionLocal()
    row = db.get(Invoice, _uuid.UUID(ai["id"]))
    row.fill_source = {"ai": {"awaiting_approval": True}}
    db.commit()
    db.close()
    assert s(api, "pending approval")["awaiting_approval"] == 1
    assert {x["id"]: x["status"] for x in s(api, ai["invoice_number"])["invoices"]}[ai["id"]] == "to_approve"
    assert s(api, "arjun")["awaiting_approval"] is None


def test_smart_search_status_amount_lines_and_typos(api):
    ns = api.customer("Northstar Digital Systems Inc.")
    sc = api.customer("Softcom Systems, Inc.")
    late = api.invoice(ns, issue_date="2026-01-01", due_date="2026-01-31",
                       lines=[{"name": "Senior React Developer - Rohan Verma", "quantity": "80", "unit_price": "68"}])
    api.post(f"/invoices/{late['id']}/status", json={"status": "sent"})
    other_late = api.invoice(sc, issue_date="2026-01-01", due_date="2026-01-31")
    api.post(f"/invoices/{other_late['id']}/status", json={"status": "sent"})
    draft = api.invoice(ns)

    # "overdue": every overdue invoice, and a link to the list
    out = s(api, "overdue")
    f = out["invoice_filter"]
    assert f["status"] == "overdue" and f["count"] == 2 and f["url"] == "/sales/invoices?status=overdue" and f["customer"] is None
    assert {i["id"] for i in out["invoices"]} == {late["id"], other_late["id"]}
    # with a customer: only theirs, and the link carries the customer
    out = s(api, "north overdue invoices")
    f = out["invoice_filter"]
    assert f["count"] == 1 and f["customer"] == "Northstar Digital Systems Inc." and f["url"] == f"/sales/invoices?status=overdue&customer={ns}"
    assert f["totals"] == [{"currency": "INR", "amount": "5440.00"}] and [i["id"] for i in out["invoices"]] == [late["id"]]
    assert s(api, "unpaid")["invoice_filter"]["url"] == "/sales/invoices?tab=unpaid"
    d = s(api, "north drafts")
    assert d["invoice_filter"]["count"] == 1 and d["invoices"][0]["id"] == draft["id"]
    api.delete(f"/invoices/{draft['id']}")
    a = s(api, "archived")
    assert a["invoice_filter"]["count"] == 1 and a["invoice_filter"]["url"] == "/sales/invoices?tab=archive"
    assert s(api, "north")["invoice_filter"] is None

    # amount: the invoice total (or what's still due)
    assert late["id"] in [i["id"] for i in s(api, "5440")["invoices"]]
    assert late["id"] in [i["id"] for i in s(api, "5,440.00")["invoices"]]
    # a line on the invoice
    hit = [i for i in s(api, "react developer")["invoices"] if i["id"] == late["id"]][0]
    assert hit["line"] == "Senior React Developer - Rohan Verma"
    # spelling mistakes
    assert [c["name"] for c in s(api, "nortstar")["customers"]] == ["Northstar Digital Systems Inc."]
    assert [c["name"] for c in s(api, "sofcom")["customers"]] == ["Softcom Systems, Inc."]
    assert s(api, "zzzzzz")["customers"] == []


def test_search_by_amount_while_typing_and_in_words(api):
    c = api.customer("Northstar Digital Systems Inc.")
    a = api.invoice(c, lines=[{"name": "Dev", "quantity": "80", "unit_price": "68"}])       # 5,440.00
    b = api.invoice(c, lines=[{"name": "Dev", "quantity": "1", "unit_price": "5445.50"}])   # 5,445.50
    big = api.invoice(c, lines=[{"name": "Dev", "quantity": "1", "unit_price": "185000"}])  # 1,85,000.00
    ids = lambda q: [i["id"] for i in s(api, q)["invoices"]]
    assert set(ids("544")) >= {a["id"], b["id"]}                  # still typing
    assert ids("5440")[0] == a["id"] and ids("5,440.00")[0] == a["id"]
    assert ids("5445.5") == [b["id"]]
    assert ids("₹1,85,000")[0] == big["id"] and ids("1.85 lakh")[0] == big["id"] and ids("185k")[0] == big["id"]
    assert ids("INR 5440")[0] == a["id"] and ids("5440 rs")[0] == a["id"]
    assert big["id"] not in ids("54")                              # 2 digits: exact only
    # payments too
    api.post(f"/invoices/{a['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{a['id']}/payments", json={"amount": "2720", "method": "upi"})
    assert s(api, "272")["payments"][0]["invoice_number"] == a["invoice_number"]
    assert a["id"] in ids("2720")   # what's still due


def test_dates_phone_address_invoice_text_and_notifications(api):
    import uuid as _uuid
    from datetime import date, timedelta

    from app.core.notify import notify
    from app.db.session import SessionLocal
    from app.models.notification import NotificationEvent

    ns = api.customer("Northstar Digital Systems Inc.", phone="+1 (781) 555-0172",
                      billing_address="77 Commerce Way, Floor 4, Burlington, MA 01803")
    sc = api.customer("Softcom Systems, Inc.")
    oct_inv = api.invoice(ns, issue_date="2026-10-05", due_date="2026-11-04", summary="Project Phoenix - October",
                          notes="Q4 milestone 2 as per PO amendment 3", payment_terms="net_30")
    nov_inv = api.invoice(ns, issue_date="2026-11-03", due_date="2026-12-03", footer="Thank you for your business")
    api.invoice(sc, issue_date="2026-11-04", due_date="2026-12-04")

    # dates
    f = s(api, "october 2026")["invoice_filter"]
    assert f["count"] == 1 and f["from"] == "2026-10-01" and f["to"] == "2026-10-31"
    assert f["url"] == "/sales/invoices?tab=all&from=2026-10-01&to=2026-10-31" and f["title"].startswith("Invoices · October 2026")
    f = s(api, "north nov 2026 invoices")["invoice_filter"]
    assert f["count"] == 1 and f["customer"] == "Northstar Digital Systems Inc."
    assert f["url"] == f"/sales/invoices?tab=all&customer={ns}&from=2026-11-01&to=2026-11-30"
    assert s(api, "3 nov 2026")["invoice_filter"]["count"] == 1
    assert s(api, "03/11/2026")["invoice_filter"]["count"] == 1
    assert s(api, "2026-11-04")["invoices"][0]["customer"] == "Softcom Systems, Inc."
    d = s(api, "draft october 2026")["invoice_filter"]
    assert d["status"] == "draft" and d["count"] == 1 and "&from=2026-10-01" in d["url"]
    today = date.today()
    tm = s(api, "this month")["invoice_filter"]
    assert tm["from"] == today.replace(day=1).isoformat()
    lm = s(api, "pichle mahine")["invoice_filter"]
    assert lm["to"] == (today.replace(day=1) - timedelta(days=1)).isoformat()
    # payments received in a period
    api.post(f"/invoices/{oct_inv['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{oct_inv['id']}/payments", json={"amount": "100", "method": "upi", "payment_date": today.isoformat()})
    assert [p["invoice_number"] for p in s(api, "paid this month")["payments"]] == [oct_inv["invoice_number"]]

    # phone and address
    for q in ("781 555 0172", "5550172", "+1 (781) 555-0172"):
        c = s(api, q)["customers"]
        assert [x["id"] for x in c] == [ns] and c[0]["sub"] == "Phone +1 (781) 555-0172", q
    c = s(api, "burlington")["customers"]
    assert c[0]["id"] == ns and c[0]["sub"].startswith("Address:") and "Burlington" in c[0]["sub"]

    # what's written on the invoice
    hit = {i["id"]: i for i in s(api, "phoenix")["invoices"]}[oct_inv["id"]]
    assert hit["found"] == "Subheading: Project Phoenix - October"
    hit = {i["id"]: i for i in s(api, "milestone 2")["invoices"]}[oct_inv["id"]]
    assert hit["found"].startswith("Notes: ") and "milestone 2" in hit["found"]
    assert nov_inv["id"] in [i["id"] for i in s(api, "thank you for your")["invoices"]]
    assert [i["id"] for i in s(api, "net 30")["invoices"]] == [oct_inv["id"]]

    # notifications
    db = SessionLocal()
    biz = _uuid.UUID(api.biz)
    notify(db, biz, NotificationEvent.REMINDER_SENT, "Payment reminder to Softcom failed: mailbox not connected",
           link="/sales/bill-from-timesheets?mail=settings")
    notify(db, biz, NotificationEvent.REMINDER_SENT, "Timesheet from kavya@example.com couldn't be read")
    db.commit()
    db.close()
    n = s(api, "failed")["notifications"]
    assert [x["message"] for x in n] == ["Payment reminder to Softcom failed: mailbox not connected"]
    assert n[0]["url"] == "/sales/bill-from-timesheets?mail=settings"
    n = s(api, "kavya couldn't")["notifications"]
    assert n[0]["url"] == "/notifications"


def test_typos_document_details_hours_currency_tax_emails_and_ai_runs(api, monkeypatch):
    import copy
    import uuid as _uuid
    from datetime import datetime, timezone

    import fake_llm
    from fake_llm import F
    from test_customer_from_documents import MSA, MSA_TEXT, PO, PO_TEXT, pdf, upload

    from app.db.session import SessionLocal
    from app.models.ai_run import AiRun
    from app.models.invoice_email import InvoiceEmail

    c = api.customer("Brightline Technologies Inc.")
    po = copy.deepcopy(PO)
    po["resources"][0]["start_date"] = F("2026-11-03", "Start: November 3, 2026")
    po["resources"][0]["end_date"] = F("2027-04-30", "End: April 30, 2027")
    [po_id, msa_id] = upload(api, monkeypatch, {"BL_PO.pdf": (PO_TEXT, po), "BL_MSA.pdf": (MSA_TEXT, MSA)})

    # spelling mistakes in what search understands
    late = api.invoice(c, issue_date="2026-01-01", due_date="2026-01-31")
    api.post(f"/invoices/{late['id']}/status", json={"status": "sent"})
    out = s(api, "overdeu")
    assert out["corrected"] == "overdue" and out["invoice_filter"]["status"] == "overdue"
    assert s(api, "unpiad")["invoice_filter"]["status"] == "unpaid"
    assert s(api, "janury 2026")["invoice_filter"]["from"] == "2026-01-01"
    assert s(api, "brightline")["corrected"] is None  # names are never "corrected"

    # document type, end client, contract dates
    assert [d["id"] for d in s(api, "po")["documents"]] == [po_id]
    assert [d["id"] for d in s(api, "brightline msa")["documents"]] == [msa_id]
    assert [d["id"] for d in s(api, "purchase orders")["documents"]] == [po_id]
    hit = s(api, "northwind")["documents"]
    assert [d["id"] for d in hit] == [po_id] and "End client: Northwind Bank" in hit[0]["sub"]
    assert s(api, "nortwind")["documents"][0]["id"] == po_id  # typo
    hit = s(api, "april 2027")["documents"]
    assert [d["id"] for d in hit] == [po_id] and "Ends 30 Apr 2027" in hit[0]["sub"]
    assert "Starts 3 Nov 2026" in s(api, "po november 2026")["documents"][0]["sub"]

    # timesheet hours
    ts = {"document_type": F("timesheet", "TIMESHEET"),
          "timesheets": [{"name": F("Kavya Rao", "Kavya Rao"), "period_start": F("2026-10-01", "01/10/2026"),
                          "period_end": F("2026-10-31", "31/10/2026"), "regular_hours": F(160, "160"), "overtime_hours": F(8, "8")}]}
    monkeypatch.setitem(fake_llm.REPLIES, "TS_Kavya.pdf", ts)
    api.post("/document-inbox", files=[("files", ("TS_Kavya.pdf", pdf("TIMESHEET", "Kavya Rao 01/10/2026 - 31/10/2026 Regular hours 160 Overtime 8")))])
    for q in ("160 hours", "168 hrs", "kavya 160 hours", "8 hours"):
        t = s(api, q)["timesheets"]
        assert [x["filename"] for x in t] == ["TS_Kavya.pdf"], q
    assert "168 hrs (8 overtime)" in s(api, "160 hours")["timesheets"][0]["sub"]
    assert s(api, "100 hours")["timesheets"] == []

    # currency and tax
    gst = api.tax("18", "GST")
    usd = api.invoice(c, currency="USD", exchange_rate="83")
    taxed = api.invoice(c, lines=[{"name": "Dev", "quantity": "1", "unit_price": "100", "tax_ids": [gst]}])
    f = s(api, "usd invoices")["invoice_filter"]
    assert f["count"] == 1 and f["url"].endswith("&currency=USD") and f["title"].startswith("USD invoices")
    f = s(api, "gst wale invoices")["invoice_filter"]
    assert f["count"] == 1 and f["url"].endswith("&tax=GST") and "with GST" in f["title"]
    assert [i["id"] for i in s(api, "gst wale invoices")["invoices"]] == [taxed["id"]]
    assert usd["id"] in [i["id"] for i in s(api, "brightline usd")["invoices"]]

    # emails and reminders sent
    db = SessionLocal()
    db.add(InvoiceEmail(business_id=_uuid.UUID(api.biz), invoice_id=_uuid.UUID(late["id"]), from_address="me@x.com",
                        to=["ap@brightlinetech.com"], cc=[], subject="Invoice", status="sent",
                        sent_at=datetime(2026, 11, 5, tzinfo=timezone.utc)))
    db.add(AiRun(business_id=_uuid.UUID(api.biz), trigger="run_now", status="done",
                 created=[{"invoice_id": late["id"], "number": late["invoice_number"]}], attention=[], skipped=[{"doc_id": "x"}]))
    db.commit()
    db.close()
    e = s(api, "emails sent")["emails"]
    assert e[0]["title"] == f"{late['invoice_number']} emailed to ap@brightlinetech.com" and e[0]["url"] == f"/sales/invoices/{late['id']}"
    assert s(api, f"{late['invoice_number']} email")["emails"][0]["kind"] == "email"
    assert s(api, "brightline emails november 2026")["emails"][0]["kind"] == "email"
    assert s(api, "emails sent october 2026")["emails"] == []
    assert s(api, "mail connection")["emails"] == []   # a page, not history
    # AI runs
    r = s(api, "ai runs")["ai_runs"]
    assert r[0]["title"] == "AI run · 1 invoice created" and r[0]["url"] == f"/sales/invoices/{late['id']}"
    assert "1 already billed" in r[0]["sub"]
    assert s(api, "AI ne kya banaya")["ai_runs"]
