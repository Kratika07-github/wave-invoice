"""Deleted invoices go to the Archive: restore or delete permanently."""
from decimal import Decimal as D

from test_ai_billing import _bl_invoice, brightline, invoices, status, ts_upload


def _archived(api):
    r = api.get("/invoices/archived")
    assert r.status_code == 200, r.text
    return r.json()


def test_delete_moves_to_archive_and_restore_brings_it_back(api):
    c = api.customer()
    tax = api.tax("10", "VAT")
    inv = api.invoice(c, lines=[{"name": "Dev", "quantity": "10", "unit_price": "100", "tax_ids": [tax]}],
                      po_number="PO-1", notes="hello")
    before = api.get("/invoices/summary").json()
    assert api.delete(f"/invoices/{inv['id']}").status_code == 204
    # hidden everywhere
    assert api.get(f"/invoices/{inv['id']}").status_code == 404
    assert all(i["id"] != inv["id"] for i in api.get("/invoices").json())
    [a] = _archived(api)
    assert a["id"] == inv["id"] and a["invoice_number"] == inv["invoice_number"] and a["customer_name"]
    assert D(a["total"]) == D(inv["total"]) and a["deleted_at"]
    # its number is not given to a new invoice
    nxt = api.get("/invoices/next-number").json()["invoice_number"]
    assert nxt != inv["invoice_number"]
    r = api.post("/invoices", json={"customer_id": c, "invoice_number": inv["invoice_number"], "due_date": "2026-12-01",
                                     "line_items": [{"name": "x", "quantity": 1, "unit_price": 1}]})
    assert r.status_code == 400 and "Archive" in r.text
    # restore: exactly as it was
    r = api.post(f"/invoices/{inv['id']}/restore")
    assert r.status_code == 200, r.text
    back = r.json()
    assert back["invoice_number"] == inv["invoice_number"] and back["total"] == inv["total"]
    assert back["po_number"] == "PO-1" and back["notes"] == "hello" and back["tax_total"] == inv["tax_total"]
    assert _archived(api) == []
    assert api.get("/invoices/summary").json() == before


def test_delete_permanently_only_from_archive(api):
    c = api.customer()
    inv = api.invoice(c)
    assert api.delete(f"/invoices/{inv['id']}/permanent").status_code == 404  # not archived yet
    api.delete(f"/invoices/{inv['id']}")
    assert api.delete(f"/invoices/{inv['id']}/permanent").status_code == 204
    assert _archived(api) == []
    assert api.post(f"/invoices/{inv['id']}/restore").status_code == 404
    # its number is free again, and the customer can now be deleted
    assert api.delete(f"/customers/{c}").status_code == 204


def test_customer_with_archived_invoice_says_so(api):
    c = api.customer()
    inv = api.invoice(c)
    api.delete(f"/invoices/{inv['id']}")
    r = api.delete(f"/customers/{c}")
    assert r.status_code == 400 and "Archive" in r.text


def test_paid_invoice_still_cannot_be_deleted(api):
    c = api.customer()
    i = api.invoice(c)["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    api.post(f"/invoices/{i}/payments", json={"amount": "100", "method": "upi"})
    assert api.delete(f"/invoices/{i}").status_code == 400
    assert _archived(api) == []


def test_sent_invoice_archived_and_restored_keeps_status(api):
    i = api.invoice(api.customer())["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    api.delete(f"/invoices/{i}")
    assert _archived(api)[0]["status"] == "sent"
    assert api.post(f"/invoices/{i}/restore").json()["status"] == "sent"


def test_archived_timesheet_invoice_can_be_billed_again_and_restore_is_refused(api):
    cid = brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    [doc] = ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, inv = _bl_invoice(api)
    assert api.delete(f"/invoices/{first['invoice_id']}").status_code == 204
    # the hours are free again: bill them by hand
    api.post("/ai-billing/switch", json={"enabled": False})
    r = api.post("/billing-run/create", json={"document_ids": [doc["id"]], "selections": [{"customer_id": cid, "label": inv["fill_source"]["proposal_label"]}]})
    assert r.status_code == 200 and len(r.json()["created"]) == 1, r.text
    # restoring the old one would bill them twice
    r = api.post(f"/invoices/{first['invoice_id']}/restore")
    assert r.status_code == 409 and "twice" in r.text
    assert len(_archived(api)) == 1


def test_ai_reject_goes_to_the_archive(api):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    first, _ = _bl_invoice(api)
    assert api.post("/ai-billing/reject", json={"invoice_id": first["invoice_id"]}).status_code == 200
    arch = _archived(api)
    assert len(arch) == 1 and arch[0]["id"] == first["invoice_id"] and arch[0]["made_by_ai"]


def test_restored_invoice_is_marked_and_listed_normally(api):
    c = api.customer()
    inv = api.invoice(c)
    assert api.get(f"/invoices/{inv['id']}").json()["restored_at"] is None
    api.delete(f"/invoices/{inv['id']}")
    assert _archived(api)[0]["customer_id"] == c
    back = api.post(f"/invoices/{inv['id']}/restore").json()
    assert back["restored_at"] and back["status"] == "draft"
    listed = [i for i in api.get("/invoices").json() if i["id"] == inv["id"]]
    assert listed and listed[0]["restored_at"]
    # deleting it again takes it off the Restored tab
    api.delete(f"/invoices/{inv['id']}")
    back = api.post(f"/invoices/{inv['id']}/restore").json()
    assert back["restored_at"]
    api.delete(f"/invoices/{inv['id']}")
    from app.db.session import SessionLocal
    from app.models.invoice import Invoice
    import uuid
    db = SessionLocal()
    row = db.query(Invoice).filter(Invoice.id == uuid.UUID(inv["id"])).execution_options(include_archived=True).one()
    assert row.restored_at is None and row.deleted_at is not None
    db.close()
