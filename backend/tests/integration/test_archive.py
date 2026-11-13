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


def test_sent_invoice_is_voided_not_deleted_and_kept(api):
    i = api.invoice(api.customer())["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    r = api.delete(f"/invoices/{i}")
    assert r.status_code == 400 and "voided instead" in r.json()["detail"]
    r = api.post(f"/invoices/{i}/void", json={"reason": "duplicate", "note": "  Sent twice  "})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["status"] == "void" and v["void_reason_label"] == "Duplicate invoice" and v["void_note"] == "Sent twice"
    assert v["voided_by"] and v["voided_at"]
    [a] = _archived(api)
    assert a["status"] == "void" and a["void_reason"] == "duplicate" and a["void_note"] == "Sent twice"
    # kept for the records: no restore, no permanent delete
    r = api.post(f"/invoices/{i}/restore")
    assert r.status_code == 400 and "Duplicate" in r.json()["detail"]
    assert api.delete(f"/invoices/{i}/permanent").status_code == 400
    # still viewable, its PDF says VOID, and it can be duplicated (new number)
    assert api.get(f"/invoices/{i}").json()["status"] == "void"
    pdf = api.get(f"/invoices/{i}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    dup = api.post(f"/invoices/{i}/duplicate").json()
    assert dup["status"] == "draft" and dup["invoice_number"] != v["invoice_number"]
    # but not edited, emailed, paid or voided again
    assert api.patch(f"/invoices/{i}", json={"notes": "x"}).status_code == 404
    assert api.post(f"/invoices/{i}/payments", json={"amount": "1", "method": "upi"}).status_code == 404
    assert api.post(f"/invoices/{i}/void", json={"reason": "duplicate"}).status_code == 404
    assert api.get("/invoices").json()[0]["id"] == dup["id"]  # not in the invoice list


def test_void_rules(api):
    c = api.customer()
    d = api.invoice(c)["id"]
    r = api.post(f"/invoices/{d}/void", json={"reason": "duplicate"})
    assert r.status_code == 400 and "delete it instead" in r.json()["detail"]  # a draft is deleted
    s = api.invoice(c)["id"]
    api.post(f"/invoices/{s}/status", json={"status": "sent"})
    assert api.post(f"/invoices/{s}/void", json={"reason": "bogus"}).status_code == 422
    r = api.post(f"/invoices/{s}/void", json={"reason": "other"})
    assert r.status_code == 400 and "note" in r.json()["detail"]  # "Other" needs a note
    api.post(f"/invoices/{s}/payments", json={"amount": "10", "method": "upi"})
    r = api.post(f"/invoices/{s}/void", json={"reason": "wrong_details"})
    assert r.status_code == 400 and "payments recorded" in r.json()["detail"]
    # cancelling by status is gone
    v = api.invoice(c)["id"]
    api.post(f"/invoices/{v}/status", json={"status": "sent"})
    assert api.post(f"/invoices/{v}/status", json={"status": "cancelled"}).status_code == 400
    assert api.post(f"/invoices/{v}/status", json={"status": "void"}).status_code == 400
    assert api.post(f"/invoices/{v}/void", json={"reason": "other", "note": "client asked"}).status_code == 200
    # the number is never given again, even as the highest one
    assert api.get("/invoices/next-number").json()["invoice_number"] != api.get(f"/invoices/{v}").json()["invoice_number"]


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


def test_customer_with_a_void_invoice_is_kept(api):
    c = api.customer("Kept Co")
    i = api.invoice(c)["id"]
    api.post(f"/invoices/{i}/status", json={"status": "sent"})
    api.post(f"/invoices/{i}/void", json={"reason": "duplicate"})
    r = api.delete(f"/customers/{c}")
    assert r.status_code == 400 and "void invoices" in r.json()["detail"]
    assert api.get(f"/customers/{c}").status_code == 200
