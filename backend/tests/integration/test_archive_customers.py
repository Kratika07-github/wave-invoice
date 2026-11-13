"""Archive a customer (like QuickBooks "Make inactive"): a customer with
invoices can't be deleted, so it's archived instead. Hidden from new work,
records kept, restorable; a document for it never makes a second customer."""
from test_customer_from_documents import MSA, MSA_TEXT, PO, PO_TEXT, draft, upload


def _sent(api, c, paid=False):
    i = api.invoice(c)
    api.post(f"/invoices/{i['id']}/status", json={"status": "sent"})
    if paid:
        api.post(f"/invoices/{i['id']}/payments", json={"amount": i["total"], "method": "upi"})
    return i


def test_customer_without_invoices_is_still_deleted(api):
    c = api.customer()
    check = api.get(f"/customers/{c}/delete-check").json()
    assert check["can_delete"] is True and check["invoices"] == 0
    assert api.delete(f"/customers/{c}").status_code == 204


def test_delete_check_offers_archive_and_archive_hides_it(api):
    c = api.customer()
    paid = _sent(api, c, paid=True)
    void = _sent(api, c)
    api.post(f"/invoices/{void['id']}/void", json={"reason": "duplicate"})
    check = api.get(f"/customers/{c}/delete-check").json()
    assert check["can_delete"] is False and check["can_archive"] is True
    assert check["invoices"] == 2 and check["void"] == 1 and check["unpaid"] == []
    r = api.post(f"/customers/{c}/archive")
    assert r.status_code == 200, r.text and r.json()["archived_at"]
    # still listed (pickers hide it on the page), still openable, invoices and statements kept
    [row] = [x for x in api.get("/customers").json() if x["id"] == c]
    assert row["archived_at"]
    assert api.get(f"/customers/{c}").json()["archived_at"]
    assert api.get(f"/invoices/{paid['id']}").status_code == 200
    # no new work for it
    r = api.post("/invoices", json={"customer_id": c, "due_date": "2026-12-01",
                                     "line_items": [{"name": "x", "quantity": 1, "unit_price": 1}]})
    assert r.status_code == 400 and "archived" in r.json()["detail"]
    assert api.post(f"/invoices/{paid['id']}/duplicate").status_code == 400
    # restore: back for new work
    r = api.post(f"/customers/{c}/restore")
    assert r.status_code == 200 and r.json()["archived_at"] is None
    assert api.post(f"/invoices/{paid['id']}/duplicate").status_code == 201


def test_customer_that_still_owes_money_is_archived_with_a_warning(api):
    """Like Zoho / Xero: allowed. The invoice stays unpaid and owed; only its reminders stop."""
    c = api.customer()
    i = _sent(api, c)
    check = api.get(f"/customers/{c}/delete-check").json()
    assert check["can_archive"] is True and check["unpaid"][0]["number"] == i["invoice_number"]
    assert check["unpaid_totals"][0]["amount"] == i["total"]
    assert api.post(f"/customers/{c}/archive").status_code == 200
    inv = api.get(f"/invoices/{i['id']}").json()
    assert inv["status"] == "sent" and inv["amount_due"] == i["total"]
    # a payment can still be recorded
    r = api.post(f"/invoices/{i['id']}/payments", json={"amount": "1", "method": "upi"})
    assert r.status_code in (200, 201), r.text


def test_draft_of_archived_customer_can_still_be_edited(api):
    c = api.customer()
    d = api.invoice(c)
    assert api.post(f"/customers/{c}/archive").status_code == 200
    r = api.patch(f"/invoices/{d['id']}", json={"customer_id": c, "notes": "kept"})
    assert r.status_code == 200, r.text


def test_document_for_archived_customer_waits_and_no_second_customer(api, monkeypatch):
    c = api.customer("Brightline Technologies Inc.")
    assert api.post(f"/customers/{c}/archive").status_code == 200
    [doc] = upload(api, monkeypatch, {"BL_PO.pdf": (PO_TEXT, PO)})
    row = next(d for d in api.get("/document-inbox").json() if d["id"] == doc)
    assert row["state"] == "archived" and row["customer_id"] is None and row["new_customer"] is None
    assert row["archived"] == {"id": c, "name": "Brightline Technologies Inc."}
    assert "archived" in row["reason"]
    # creating it again is refused
    r = api.post(f"/document-inbox/{doc}/create-customer", json={"name": "AP", "company": "Brightline Technologies Inc."})
    assert r.status_code == 409 and "archived" in r.json()["detail"]
    # New Customer -> Fill from documents knows it too
    [msa] = upload(api, monkeypatch, {"BL_MSA.pdf": (MSA_TEXT, MSA)})
    d = draft(api, [msa])
    assert d["existing"] == {"id": c, "name": "Brightline Technologies Inc.", "archived": True}
    # typing the name by hand
    assert api.get("/customers/archived-match", params={"name": "Brightline Technologies, Inc"}).json()["id"] == c
    assert api.get("/customers/archived-match", params={"name": "Someone Else"}).json() is None
    # restore files the waiting document
    api.post(f"/customers/{c}/restore")
    row = next(d for d in api.get("/document-inbox").json() if d["id"] == doc)
    assert row["state"] == "assigned" and row["customer_id"] == c


def test_save_without_restoring(api, monkeypatch):
    c = api.customer("Brightline Technologies Inc.")
    api.post(f"/customers/{c}/archive")
    [doc] = upload(api, monkeypatch, {"BL_PO.pdf": (PO_TEXT, PO)})
    r = api.patch(f"/document-inbox/{doc}", json={"customer_id": c})
    assert r.status_code == 200 and r.json()["customer_id"] == c
    assert r.json()["customer_name"] == "Brightline Technologies Inc. (archived)"
    assert api.get(f"/customers/{c}").json()["archived_at"]  # still archived
