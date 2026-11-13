"""Manual invoice flow through the real API + PostgreSQL."""
import io
from decimal import Decimal as D

import pdfplumber

from conftest import Api


def money(x):
    return D(str(x))


# ---------------------------------------------------------------- create + totals

def test_create_minimal_invoice(api):
    c = api.customer()
    inv = api.invoice(c)
    assert inv["status"] == "draft"
    assert money(inv["subtotal"]) == 1000 and money(inv["total"]) == 1000
    assert money(inv["amount_due"]) == 1000 and money(inv["amount_paid"]) == 0
    assert inv["invoice_number"]
    assert inv["currency"] == "INR" and money(inv["exchange_rate"]) == 1


def test_numbers_increment_and_next_number(api):
    c = api.customer()
    a = api.invoice(c)
    nxt = api.get("/invoices/next-number").json()["invoice_number"]
    b = api.invoice(c)
    assert b["invoice_number"] == nxt != a["invoice_number"]


def test_duplicate_number_rejected(api):
    c = api.customer()
    api.invoice(c, invoice_number="INV-777")
    r = api.post("/invoices", json={"customer_id": c, "invoice_number": "inv-777", "due_date": "2026-12-01",
                                     "line_items": [{"name": "x", "quantity": 1, "unit_price": 1}]})
    assert r.status_code == 400 and "already used" in r.text


def test_multi_line_tax_discount_math(api):
    c = api.customer()
    gst = api.tax("18")
    inv = api.invoice(c, lines=[
        {"name": "Dev", "quantity": "176", "unit_price": "72", "unit": "hour", "tax_ids": [gst]},
        {"name": "PM", "quantity": "1", "unit_price": "9500", "unit": "month"},
        {"name": "Expenses", "description": "Travel", "quantity": "1", "unit_price": "333.33"},
    ], discount_type="percent", discount_value="10")
    sub = D("176") * 72 + 9500 + D("333.33")
    assert money(inv["subtotal"]) == sub
    assert money(inv["discount_amount"]) == (sub * D("0.10")).quantize(D("0.01"))
    # tax applies to the taxed line after its share of the discount
    assert money(inv["tax_total"]) > 0
    assert money(inv["total"]) == money(inv["subtotal"]) - money(inv["discount_amount"]) + money(inv["tax_total"])
    units = [l["unit"] for l in inv["line_items"]]
    assert units == ["hour", "month", None]
    assert inv["tax_breakdown"][0]["abbreviation"] == "GST"


def test_amount_discount_and_rounding(api):
    c = api.customer()
    inv = api.invoice(c, lines=[{"name": "A", "quantity": "3", "unit_price": "33.33"}], discount_type="amount", discount_value="0.99")
    assert money(inv["subtotal"]) == D("99.99") and money(inv["total"]) == D("99.00")


def test_fractional_quantity(api):
    c = api.customer()
    inv = api.invoice(c, lines=[{"name": "PM", "quantity": "0.91", "unit_price": "9500", "unit": "month"}])
    assert money(inv["total"]) == D("8645.00")


# ---------------------------------------------------------------- validation

def test_validation_errors(api):
    c = api.customer()
    bad = [
        {"customer_id": c, "due_date": "2026-12-01", "line_items": []},
        {"customer_id": c, "due_date": "2026-12-01", "line_items": [{"quantity": 1, "unit_price": 1}]},
        {"customer_id": c, "due_date": "2026-12-01", "line_items": [{"name": "x", "quantity": -1, "unit_price": 1}]},
        {"customer_id": c, "due_date": "2026-12-01", "line_items": [{"name": "x", "quantity": 1, "unit_price": -5}]},
        {"customer_id": c, "issue_date": "2026-12-05", "due_date": "2026-12-01", "line_items": [{"name": "x"}]},
        {"customer_id": c, "due_date": "2026-12-01", "discount_type": "percent", "discount_value": 150, "line_items": [{"name": "x"}]},
        {"customer_id": c, "due_date": "2026-12-01", "currency": "usd", "line_items": [{"name": "x"}]},
        {"customer_id": c, "due_date": "2026-12-01", "line_items": [{"name": "x", "unit": "year"}]},
    ]
    for body in bad:
        r = api.post("/invoices", json=body)
        assert r.status_code == 422, (body, r.status_code, r.text)


def test_foreign_currency_needs_rate(api):
    c = api.customer()
    r = api.post("/invoices", json={"customer_id": c, "due_date": "2026-12-01", "currency": "USD", "line_items": [{"name": "x"}]})
    assert r.status_code == 400 and "exchange rate" in r.text
    inv = api.invoice(c, currency="USD", exchange_rate="88.5")
    assert inv["currency"] == "USD" and money(inv["exchange_rate"]) == D("88.5")


def test_other_business_customer_and_tax_rejected(client, api):
    other = Api(client)
    oc = other.customer("Other Co")
    otax = other.tax("5")
    c = api.customer()
    r = api.post("/invoices", json={"customer_id": oc, "due_date": "2026-12-01", "line_items": [{"name": "x"}]})
    assert r.status_code == 404
    r = api.post("/invoices", json={"customer_id": c, "due_date": "2026-12-01", "line_items": [{"name": "x", "tax_ids": [otax]}]})
    assert r.status_code in (400, 404), r.text


def test_cannot_read_another_business_invoice(client, api):
    inv = api.invoice(api.customer())
    other = Api(client)
    assert other.c.get(f"{api.base}/invoices/{inv['id']}", headers=other.h).status_code == 404
    assert other.get(f"/invoices/{inv['id']}").status_code == 404


# ---------------------------------------------------------------- edit / status / payments

def test_update_draft_lines_and_fields(api):
    c = api.customer()
    c2 = api.customer("Kforce Inc.")
    inv = api.invoice(c)
    r = api.patch(f"/invoices/{inv['id']}", json={
        "customer_id": c2, "po_number": "PO-9", "notes": "Thanks",
        "line_items": [{"name": "Waseem", "quantity": "168", "unit_price": "70", "unit": "hour"}],
        "column_settings": {"items_label": "Consultant", "units_label": "Hours", "price_label": "Rate"}})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["customer_id"] == c2 and j["po_number"] == "PO-9" and money(j["total"]) == D("11760")
    assert j["column_settings"]["units_label"] == "Hours" and j["line_items"][0]["unit"] == "hour"


def test_status_rules(api):
    inv = api.invoice(api.customer())
    i = inv["id"]
    assert api.post(f"/invoices/{i}/status", json={"status": "paid"}).status_code == 400
    assert api.post(f"/invoices/{i}/status", json={"status": "sent"}).status_code == 200
    assert api.post(f"/invoices/{i}/status", json={"status": "draft"}).status_code == 400
    assert api.delete(f"/invoices/{i}").status_code == 400  # sent: voided, not deleted


def test_invoice_with_payments_cannot_be_deleted(api):
    c = api.customer()
    i = api.invoice(c)["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    api.post(f"/invoices/{i}/payments", json={"amount": "100", "method": "upi"})
    r = api.delete(f"/invoices/{i}")
    assert r.status_code == 400 and "payments recorded" in r.text
    # a viewed one with no payments is voided (not deleted)
    j = api.invoice(c)["id"]
    api.post(f"/invoices/{j}/status", json={"status": "sent"})
    api.post(f"/invoices/{j}/status", json={"status": "viewed"})
    assert api.delete(f"/invoices/{j}").status_code == 400
    assert api.post(f"/invoices/{j}/void", json={"reason": "customer_cancelled"}).status_code == 200


def test_payments_drive_status_and_amount_due(api):
    inv = api.invoice(api.customer())
    i = inv["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    r = api.post(f"/invoices/{i}/payments", json={"amount": "400", "method": "bank_transfer"}); assert r.status_code == 201, r.text
    j = api.get(f"/invoices/{i}").json()
    assert j["status"] == "partially_paid" and money(j["amount_due"]) == 600
    over = api.post(f"/invoices/{i}/payments", json={"amount": "601", "method": "upi"})
    assert over.status_code == 400, over.text
    # total can't drop below what's paid
    r2 = api.patch(f"/invoices/{i}", json={"line_items": [{"name": "x", "quantity": 1, "unit_price": 100}]})
    assert r2.status_code == 400
    p = api.post(f"/invoices/{i}/payments", json={"amount": "600", "method": "upi"}).json()
    j = api.get(f"/invoices/{i}").json()
    assert j["status"] == "paid" and money(j["amount_due"]) == 0
    assert api.patch(f"/invoices/{i}", json={"notes": "x"}).status_code == 400  # paid can't be edited
    assert api.delete(f"/invoices/{i}/payments/{p['id']}").status_code in (200, 204)
    j = api.get(f"/invoices/{i}").json()
    assert j["status"] == "partially_paid" and money(j["amount_due"]) == 600


def test_currency_locked_after_payment(api):
    inv = api.invoice(api.customer(), currency="USD", exchange_rate="88")
    i = inv["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    api.post(f"/invoices/{i}/payments", json={"amount": "10", "method": "other"})
    r = api.patch(f"/invoices/{i}", json={"currency": "EUR", "exchange_rate": "95"})
    assert r.status_code == 400


def test_summary_in_usd(api):
    import conftest
    c = api.customer()
    a = api.invoice(c, currency="USD", exchange_rate="88", issue_date="2026-01-01", due_date="2026-01-15")
    b = api.invoice(c, lines=[{"name": "x", "quantity": "1", "unit_price": "88500"}], issue_date="2026-01-01", due_date="2026-01-15")
    for i in (a, b):
        api.post(f"/invoices/{i['id']}/status", json={"status": "sent"})
    s = api.get("/invoices/summary").json()
    # $1,000 USD invoice + Rs 88,500 INR invoice at 88.50 per USD = $2,000
    assert s["currency"] == "USD" and money(s["overdue"]) == D("2000.00") and s["overdue_count"] == 2
    conftest.FX_DOWN.append(1)
    try:
        s = api.get("/invoices/summary").json()  # no USD rate -> home currency, as before
        assert s["currency"] == "INR" and money(s["overdue"]) == D("176500.00")
    finally:
        conftest.FX_DOWN.clear()


def test_summary_empty_is_usd(api):
    s = api.get("/invoices/summary").json()
    assert s["currency"] == "USD" and money(s["overdue"]) == 0


def test_list_and_filters_dont_crash(api):
    c = api.customer()
    for _ in range(3):
        api.invoice(c)
    r = api.get("/invoices")
    assert r.status_code == 200 and len(r.json()) == 3


# ---------------------------------------------------------------- duplicate / delete / pdf

def test_duplicate_keeps_units_and_notes(api):
    inv = api.invoice(api.customer(), lines=[{"name": "Arjun", "quantity": "176", "unit_price": "72", "unit": "hour"}],
                      notes="Kindly remit", column_settings={"items_label": "Consultant", "units_label": "Hours", "price_label": "Rate"})
    r = api.post(f"/invoices/{inv['id']}/duplicate")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["invoice_number"] != inv["invoice_number"] and d["status"] == "draft"
    assert d["line_items"][0]["unit"] == "hour" and d["notes"] == "Kindly remit"
    assert d["column_settings"]["units_label"] == "Hours"


def test_delete_draft(api):
    inv = api.invoice(api.customer())
    assert api.delete(f"/invoices/{inv['id']}").status_code == 204
    assert api.get(f"/invoices/{inv['id']}").status_code == 404


def pdf_text(resp):
    with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def test_pdf_shows_units_headings_totals(api):
    gst = api.tax("18")
    inv = api.invoice(api.customer(), currency="USD", exchange_rate="88.5", lines=[
        {"name": "Arjun Mehta", "description": "Senior Java Developer", "quantity": "176", "unit_price": "72", "unit": "hour", "tax_ids": [gst]},
        {"name": "Kavya Rao", "quantity": "1", "unit_price": "9500", "unit": "month"},
        {"name": "Setup fee", "quantity": "1", "unit_price": "250", "unit": "fixed"},
    ], column_settings={"items_label": "Consultant", "units_label": "Qty", "price_label": "Rate"},
        notes="Kindly remit payment as per the agreed payment terms.")
    r = api.get(f"/invoices/{inv['id']}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    t = pdf_text(r)
    for want in ["Consultant", "Qty", "Rate", "176 hrs", "1 month", "Arjun Mehta", "Kavya Rao", "Kindly remit", "GST"]:
        assert want in t, (want, t)
    assert "12,672.00" in t and "9,500.00" in t
    assert inv["total"].split(".")[0][:2] in t.replace(",", "")


def test_pdf_long_text_and_many_lines(api):
    lines = [{"name": f"Consultant {i} " + "X" * 60, "description": "Long description " * 20,
              "quantity": "8", "unit_price": "10", "unit": "hour"} for i in range(40)]
    inv = api.invoice(api.customer(), lines=lines, notes="Note " * 300)
    r = api.get(f"/invoices/{inv['id']}/pdf")
    assert r.status_code == 200
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        assert len(pdf.pages) >= 2


def test_pdf_unicode_names(api):
    inv = api.invoice(api.customer("Société Générale – Café"), lines=[{"name": "José Müller – ₹ advance", "quantity": 1, "unit_price": 10}])
    r = api.get(f"/invoices/{inv['id']}/pdf")
    assert r.status_code == 200


def test_estimate_converts_with_units(api):
    c = api.customer()
    r = api.post("/estimates", json={"customer_id": c, "issue_date": "2026-11-01", "expiry_date": "2026-12-01",
                                     "line_items": [{"name": "Arjun", "quantity": "160", "unit_price": "72", "unit": "hour"}]})
    assert r.status_code == 201, r.text
    e = r.json()
    r = api.post(f"/estimates/{e['id']}/convert-to-invoice")
    assert r.status_code in (200, 201), r.text
    inv_id = r.json()["converted_invoice_id"]
    inv = api.get(f"/invoices/{inv_id}").json()
    assert inv["line_items"][0]["unit"] == "hour" and money(inv["total"]) == D("11520")


def test_review_fields_round_trip(api):
    inv = api.invoice(api.customer(), review_fields=["reference", "lines.0.quantity"],
                      fill_source={"document_ids": [], "proposal_label": "All consultants"})
    j = api.get(f"/invoices/{inv['id']}").json()
    assert j["review_fields"] == ["reference", "lines.0.quantity"]
    j = api.patch(f"/invoices/{inv['id']}", json={"review_fields": []}).json()
    assert j["review_fields"] == []


def test_customer_with_invoices_cannot_be_deleted(api):
    c = api.customer()
    api.invoice(c)
    r = api.delete(f"/customers/{c}")
    assert r.status_code == 400


def test_customer_saved_headings(api):
    c = api.customer()
    cols = {"items_label": "Resource", "units_label": "Hours Worked", "price_label": "Bill Rate", "amount_label": "Total"}
    r = api.patch(f"/customers/{c}", json={"invoice_columns": cols})
    assert r.status_code == 200 and r.json()["invoice_columns"]["price_label"] == "Bill Rate"


def test_exchange_rate_endpoint(api):
    r = api.get("/exchange-rate", params={"currency": "USD", "date": "2026-11-02"})
    assert r.status_code == 200 and r.json()["rate"].startswith("88.5")
    r = api.get("/exchange-rate", params={"currency": "XXX", "date": "2026-11-02"})
    assert r.status_code in (400, 502, 503)
