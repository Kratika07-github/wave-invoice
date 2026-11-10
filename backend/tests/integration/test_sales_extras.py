"""The sales features that had no tests yet: products & services, sales taxes,
estimates, recurring invoices, customer statements, invoice attachments, plus
a few customer / business / document / dashboard endpoints and a purchases smoke."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core import receipt_storage

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
D = lambda v: Decimal(str(v))  # noqa: E731


# ------------------------------------------------------------ products & services

def test_products_services_crud(api):
    r = api.post("/products-services", json={"name": "Java Developer", "default_price": "45.50", "description": "Hourly"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert [p["name"] for p in api.get("/products-services").json()] == ["Java Developer"]
    assert D(api.get(f"/products-services/{pid}").json()["default_price"]) == D("45.50")
    r = api.patch(f"/products-services/{pid}", json={"default_price": "50"})
    assert r.status_code == 200 and D(r.json()["default_price"]) == 50
    assert api.delete(f"/products-services/{pid}").status_code == 204
    assert api.get(f"/products-services/{pid}").status_code == 404
    assert api.get("/products-services").json() == []


# ------------------------------------------------------------ sales taxes

def test_sales_tax_crud_and_on_invoice(api):
    t = api.tax("18", "GST")
    assert [x["name"] for x in api.get("/sales-taxes").json()] == ["GST"]
    r = api.patch(f"/sales-taxes/{t}", json={"rate": "12"})
    assert r.status_code == 200, r.text
    c = api.customer()
    inv = api.invoice(c, lines=[{"name": "Dev", "quantity": "10", "unit_price": "100", "tax_ids": [t]}])
    assert D(inv["subtotal"]) == 1000
    assert D(inv["total"]) == 1120  # 12% after the edit
    # an invoice keeps its total when the tax is deleted later
    assert api.delete(f"/sales-taxes/{t}").status_code == 204
    assert D(api.get(f"/invoices/{inv['id']}").json()["total"]) == 1120


# ------------------------------------------------------------ estimates

def test_estimate_full_flow(api):
    c = api.customer()
    nxt = api.get("/estimates/next-number").json()
    r = api.post("/estimates", json={"customer_id": c, "issue_date": "2026-11-02", "customer_ref": "PO-77",
                                      "line_items": [{"name": "Setup", "quantity": "2", "unit_price": "250"}]})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["estimate_number"] == nxt["estimate_number"] and e["status"] == "draft"
    assert D(e["total"]) == 500
    assert e["expiry_date"] == "2026-12-02"  # 30 days by default

    r = api.patch(f"/estimates/{e['id']}", json={"line_items": [{"name": "Setup", "quantity": "3", "unit_price": "250"}]})
    assert r.status_code == 200 and D(r.json()["total"]) == 750
    assert api.post(f"/estimates/{e['id']}/status", json={"status": "sent"}).json()["status"] == "sent"
    assert len(api.get("/estimates").json()) == 1

    pdf = api.get(f"/estimates/{e['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    dup = api.post(f"/estimates/{e['id']}/duplicate")
    assert dup.status_code == 201 and dup.json()["status"] == "draft" and dup.json()["estimate_number"] != e["estimate_number"]

    conv = api.post(f"/estimates/{e['id']}/convert-to-invoice")
    assert conv.status_code == 201, conv.text
    inv_id = conv.json()["converted_invoice_id"]
    assert conv.json()["status"] == "accepted"
    inv = api.get(f"/invoices/{inv_id}").json()
    assert inv["status"] == "draft" and D(inv["total"]) == 750 and inv["po_number"] == "PO-77"
    assert api.post(f"/estimates/{e['id']}/convert-to-invoice").status_code == 400  # only once

    assert api.delete(f"/estimates/{dup.json()['id']}").status_code == 204
    assert api.get(f"/estimates/{dup.json()['id']}").status_code == 404


# ------------------------------------------------------------ recurring invoices

def test_recurring_invoice_flow(api):
    c = api.customer()
    today = date.today()
    r = api.post("/recurring-invoices", json={"customer_id": c, "frequency": "monthly", "start_date": today.isoformat(),
                                               "due_days": 10, "line_items": [{"description": "Retainer", "quantity": "1", "unit_price": "5000"}]})
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["status"] == "active" and rec["next_run_date"] == today.isoformat()
    assert len(api.get("/recurring-invoices").json()) == 1

    r = api.patch(f"/recurring-invoices/{rec['id']}", json={"due_days": 15})
    assert r.status_code == 200 and r.json()["due_days"] == 15

    r = api.post(f"/recurring-invoices/{rec['id']}/generate-now")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1
    inv = api.get(f"/invoices/{r.json()['generated_invoice_ids'][0]}").json()
    assert D(inv["total"]) == 5000
    assert inv["due_date"] == (date.fromisoformat(inv["issue_date"]) + timedelta(days=15)).isoformat()
    after = api.get(f"/recurring-invoices/{rec['id']}").json()
    assert after["next_run_date"] > today.isoformat()  # moved a month on
    # nothing more is due today
    assert api.post("/recurring-invoices/run-due").json()["count"] == 0

    assert api.post(f"/recurring-invoices/{rec['id']}/status", json={"status": "paused"}).json()["status"] == "paused"
    assert api.post(f"/recurring-invoices/{rec['id']}/generate-now").status_code == 400
    assert api.post(f"/recurring-invoices/{rec['id']}/status", json={"status": "active"}).json()["status"] == "active"
    assert api.delete(f"/recurring-invoices/{rec['id']}").status_code == 204
    assert api.get(f"/recurring-invoices/{rec['id']}").status_code == 404
    assert api.get(f"/invoices/{inv['id']}").status_code == 200  # the invoice it made stays


def test_recurring_run_due_makes_todays(api):
    c = api.customer()
    api.post("/recurring-invoices", json={"customer_id": c, "frequency": "weekly", "start_date": date.today().isoformat(),
                                          "line_items": [{"description": "Support", "unit_price": "100"}]})
    r = api.post("/recurring-invoices/run-due")
    assert r.status_code == 200 and r.json()["count"] == 1
    assert api.post("/recurring-invoices/run-due").json()["count"] == 0  # not twice


# ------------------------------------------------------------ customer statements

def test_customer_statement_numbers(api):
    c = api.customer()
    a = api.invoice(c, issue_date="2026-10-01", due_date="2026-10-15")               # 1000, overdue
    b = api.invoice(c, issue_date="2026-11-02", due_date="2099-12-02")               # 1000, not yet due
    d = api.invoice(c)                                                                 # draft: left out
    x = api.invoice(c)                                                                 # cancelled: left out
    for i in (a, b, x):
        assert api.post(f"/invoices/{i['id']}/status", json={"status": "sent"}).status_code == 200
    api.post(f"/invoices/{x['id']}/status", json={"status": "cancelled"})
    api.post(f"/invoices/{a['id']}/payments", json={"amount": "400", "method": "upi", "payment_date": "2026-10-20"})

    s = api.get(f"/customers/{c}/statement").json()
    nums = {l["invoice_number"] for l in s["lines"]} if "lines" in s else None
    summ = s["outstanding_summary"] if "outstanding_summary" in s else s["summary"]
    assert D(summ["total_due"]) == 1600
    assert D(summ["overdue"]) == 600 and D(summ["not_yet_due"]) == 1000
    if nums is not None:
        assert d["invoice_number"] not in nums and x["invoice_number"] not in nums

    act = api.get(f"/customers/{c}/statement", params={"type": "activity", "start": "2026-09-01", "end": "2099-12-31"})
    assert act.status_code == 200, act.text
    asum = act.json().get("activity_summary") or act.json()["summary"]
    assert D(asum["invoiced"]) == 2000 and D(asum["paid"]) == 400 and D(asum["closing_balance"]) == 1600

    pdf = api.get(f"/customers/{c}/statement/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert api.get(f"/customers/{c}/statement", params={"type": "nope"}).status_code == 400


# ------------------------------------------------------------ invoice attachments

def test_invoice_attachments(api):
    c = api.customer()
    inv = api.invoice(c)
    base = f"/invoices/{inv['id']}/attachments"
    r = api.post(base, files={"file": ("timesheet.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    att = r.json()
    assert [a["original_filename"] for a in api.get(base).json()] == ["timesheet.pdf"]
    f = api.get(f"{base}/{att['id']}/file")
    assert f.status_code == 200 and f.content == PDF
    assert api.post(base, files={"file": ("x.exe", b"MZ", "application/x-msdownload")}).status_code == 400
    assert api.post(base, files={"file": ("empty.pdf", b"", "application/pdf")}).status_code == 400
    for i in range(9):
        assert api.post(base, files={"file": (f"f{i}.pdf", PDF, "application/pdf")}).status_code == 201
    assert api.post(base, files={"file": ("11.pdf", PDF, "application/pdf")}).status_code == 400  # max 10
    assert api.delete(f"{base}/{att['id']}").status_code == 204
    assert api.get(f"{base}/{att['id']}/file").status_code == 404
    assert len(api.get(base).json()) == 9


# ------------------------------------------------------------ customers / business / dashboard

def test_customer_get_and_isolation(client, api):
    from conftest import Api
    c = api.customer("Softcom Systems, Inc.")
    assert api.get(f"/customers/{c}").json()["company"] == "Softcom Systems, Inc."
    other = Api(client)
    assert other.c.get(f"{api.base}/customers/{c}", headers=other.h).status_code in (403, 404)  # not someone else's
    assert other.get(f"/customers/{c}").status_code == 404


def test_business_list_and_logo(api):
    r = api.c.get("/api/businesses", headers=api.h)
    assert r.status_code == 200 and [b["id"] for b in r.json()] == [api.biz]
    png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
    r = api.c.post(f"{api.base}/logo", headers=api.h, files={"file": ("logo.png", png, "image/png")})
    assert r.status_code == 200, r.text
    r = api.c.delete(f"{api.base}/logo", headers=api.h)
    assert r.status_code == 200, r.text
    assert api.c.get(f"{api.base}/logo", headers=api.h).status_code == 404


def test_dashboard_overdue(api):
    c = api.customer()
    late = api.invoice(c, issue_date="2026-09-01", due_date="2026-09-15")
    api.invoice(c)  # draft, not counted
    api.post(f"/invoices/{late['id']}/status", json={"status": "sent"})
    r = api.c.get(f"{api.base}/dashboard/overdue", headers=api.h)
    assert r.status_code == 200, r.text
    nums = [i["number"] for i in r.json()["invoices"]] if "invoices" in r.json() else [i["number"] for i in r.json()["items"]]
    assert nums == [late["invoice_number"]]


def test_customer_document_text_and_counts(api):
    c = api.customer()
    res = api.upload(c, "Brightline_SOW_Arjun_Kavya.pdf")
    doc = (res.get("documents") or res.get("uploaded") or [res])[0]
    did = doc["id"]
    r = api.get(f"/customers/{c}/documents/{did}/text")
    assert r.status_code == 200 and "Arjun" in str(r.json())
    r = api.post(f"/customers/{c}/documents/{did}/reprocess")
    assert r.status_code == 200, r.text


# ------------------------------------------------------------ purchases (smoke)

def test_purchases_smoke(api, tmp_path, monkeypatch):
    monkeypatch.setattr(receipt_storage, "UPLOAD_ROOT", tmp_path / "receipts")
    v = api.post("/vendors", json={"name": "AWS"}); assert v.status_code == 201, v.text
    vid = v.json()["id"]
    assert api.patch(f"/vendors/{vid}", json={"company": "Amazon"}).json()["company"] == "Amazon"
    assert len(api.get("/vendors").json()) == 1 and api.get(f"/vendors/{vid}").status_code == 200
    b = api.post("/bills", json={"vendor_id": vid, "due_date": "2026-12-01", "line_items": [{"description": "Hosting", "unit_price": "300"}]})
    assert b.status_code == 201, b.text
    bid = b.json()["id"]
    assert D(api.get(f"/bills/{bid}").json()["total"]) == 300
    assert api.patch(f"/bills/{bid}", json={"notes": "Nov"}).status_code == 200
    assert len(api.get("/bills").json()) == 1
    assert api.post(f"/bills/{bid}/payments", json={"amount": "300", "method": "bank_transfer"}).status_code == 400  # not on a draft
    assert api.post(f"/bills/{bid}/status", json={"status": "unpaid"}).status_code == 200
    p = api.post(f"/bills/{bid}/payments", json={"amount": "300", "method": "bank_transfer"})
    assert p.status_code == 201, p.text
    assert api.get(f"/bills/{bid}").json()["status"] == "paid"
    assert len(api.get(f"/bills/{bid}/payments").json()) == 1
    assert api.delete(f"/bills/{bid}/payments/{p.json()['id']}").status_code == 204
    r = api.post("/receipts", files={"file": ("r.pdf", PDF, "application/pdf")}, data={"bill_id": bid, "amount": "300"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert api.get(f"/receipts/{rid}/file").content == PDF
    assert api.patch(f"/receipts/{rid}", json={"notes": "ok"}).status_code == 200
    assert len(api.get("/receipts").json()) == 1
    assert api.delete(f"/receipts/{rid}").status_code == 204
    assert api.delete(f"/bills/{bid}").status_code == 400  # only draft bills can be deleted
    b2 = api.post("/bills", json={"vendor_id": vid, "due_date": "2026-12-01", "line_items": [{"description": "x", "unit_price": "1"}]}).json()
    assert api.delete(f"/bills/{b2['id']}").status_code == 204
