"""Notifications -> All Activity: everything done in a business, written by itself."""

import uuid

from app.core import activity
from app.db.session import SessionLocal
from app.models.email_intake import EmailMailbox
from app.models.notification import Notification, NotificationEvent

BL = "Brightline Technologies Inc."
SOW = "Brightline_SOW_Arjun_Kavya.pdf"


def feed(api, **params):
    r = api.get("/activity", params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def texts(api, **params):
    return [i["text"] for i in feed(api, **params)]


def test_invoice_story(api):
    c = api.customer(BL)
    inv = api.invoice(c, lines=[{"name": "Arjun Mehta", "quantity": "168", "unit_price": "72"}], po_number="BL-1")
    n = inv["invoice_number"]
    r = api.patch(f"/invoices/{inv['id']}", json={
        "po_number": "BL-2", "line_items": [{"name": "Arjun Mehta", "quantity": "176", "unit_price": "72"},
                                            {"name": "Kavya Rao", "quantity": "10", "unit_price": "65"}]})
    assert r.status_code == 200, r.text
    assert api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"}).status_code == 200
    r = api.post(f"/invoices/{inv['id']}/payments", json={"amount": "500", "method": "bank_transfer"})
    assert r.status_code == 201, r.text
    items = feed(api)
    t = [i["text"] for i in items]
    assert t[0] == f"You recorded a payment of INR 500.00 on {n} (bank transfer)"
    assert t[1] == f"You marked invoice {n} as sent"
    edited = next(i for i in items if i["text"] == f"You edited invoice {n}")
    assert ["P.O./S.O. number", "BL-1", "BL-2"] in edited["changes"]
    assert ["Arjun Mehta · quantity", "168", "176"] in edited["changes"]
    assert ["Added item", "", "Kavya Rao"] in edited["changes"]
    assert edited["link"] == f"/sales/invoices/{inv['id']}" and edited["label"] == n
    # One entry per save: the edit isn't split into its line steps.
    assert sum(1 for x in t if x == f"You edited invoice {n}") == 1
    assert any(x.startswith(f"You created invoice {n} for {BL}") for x in t)
    assert f"You added customer {BL}" in t
    assert all(i["actor"] == "you" and i["actor_name"] == "You" for i in items)


def test_documents_and_looks_right(api):
    c = api.customer(BL)
    [doc] = api.upload(c, SOW)["uploaded"]
    r = api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"resources.0.rate": "75.00"}})
    assert r.status_code == 200, r.text
    r = api.patch(f"/document-inbox/{doc['id']}/details", json={"changes": {"po_number": "BL-PO-4471"}})
    assert r.status_code == 200, r.text
    items = feed(api, area="documents")
    t = [i["text"] for i in items]
    assert f"You uploaded {SOW}" in t
    changed = next(i for i in items if i["text"] == f"You changed Arjun Mehta's rate on {SOW}")
    assert changed["changes"] == [["Arjun Mehta's rate", "72.00", "75.00"]]
    assert f"You checked PO number on {SOW} (Looks Right)" in t
    assert f"AI read SOW {SOW}" in t


def test_secrets_never_logged(api):
    db = SessionLocal()
    activity.set_actor(db, "you", None)
    box = EmailMailbox(business_id=uuid.UUID(api.biz), address="timesheets@dwellfox.example", host="imap.gmail.com",
                       password_enc="SECRET-ONE", folder="INBOX")
    db.add(box)
    db.commit()
    box.password_enc = "SECRET-TWO"
    db.commit()
    db.close()
    r = api.get("/activity")
    assert "SECRET" not in r.text
    t = texts(api, area="settings")
    assert "You changed the app password of timesheets@dwellfox.example" in t
    assert "You connected the mailbox timesheets@dwellfox.example" in t


def test_rolled_back_change_leaves_nothing(api):
    db = SessionLocal()
    activity.set_actor(db, "you", None)
    from app.models.customer import Customer

    db.add(Customer(business_id=uuid.UUID(api.biz), name="Ghost", company="Ghost Corp"))
    db.flush()
    db.rollback()
    db.close()
    assert not any("Ghost" in x for x in texts(api))


def test_outside_events_come_from_notifications(api):
    c = api.customer(BL)
    inv = api.invoice(c)
    db = SessionLocal()
    db.add(Notification(business_id=uuid.UUID(api.biz), invoice_id=uuid.UUID(inv["id"]),
                        event=NotificationEvent.INVOICE_OVERDUE, message=f"{inv['invoice_number']} is now overdue"))
    db.add(Notification(business_id=uuid.UUID(api.biz), invoice_id=uuid.UUID(inv["id"]),
                        event=NotificationEvent.INVOICE_PAID, message="paid"))  # already in the log as a payment
    db.commit()
    db.close()
    items = feed(api)
    over = next(i for i in items if i["text"] == f"{inv['invoice_number']} is now overdue")
    assert over["actor"] == "system" and over["link"] == f"/sales/invoices/{inv['id']}"
    assert not any(i["text"] == "paid" for i in items)
    assert texts(api, who="customer") == []
    assert all(i["actor"] == "system" for i in feed(api, who="system"))


def test_filters_and_paging(api):
    for k in range(4):
        api.customer(f"Client {k} LLC")
    assert texts(api, q="client 2") == ["You added customer Client 2 LLC"]
    assert texts(api, area="invoices") == []
    first = api.get("/activity", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    rest = api.get("/activity", params={"limit": 2, "offset": 2}).json()
    assert [i["id"] for i in rest["items"]] != [i["id"] for i in first["items"]]


def test_each_business_sees_only_its_own(api, client):
    from conftest import Api

    api.customer(BL)
    other = Api(client)
    assert other.get("/activity").json()["items"] == [] or all(BL not in i["text"] for i in other.get("/activity").json()["items"])
    r = other.c.get(f"/api/businesses/{api.biz}/activity", headers=other.h)
    assert r.status_code in (403, 404)


def test_sign_in_and_opened(client):
    em = f"u{uuid.uuid4().hex[:10]}@test.example"
    client.post("/api/auth/signup", json={"email": em, "password": "secret123"})
    tok = client.post("/api/auth/login", data={"username": em, "password": "secret123"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    biz = client.post("/api/businesses", json={"name": "Dwellfox LLC", "currency": "INR"}, headers=h).json()["id"]
    r = client.post("/api/auth/login", data={"username": em, "password": "secret123"})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/businesses/{biz}/activity/opened", headers=h).status_code == 204
    items = client.get(f"/api/businesses/{biz}/activity", params={"area": "account"}, headers=h).json()["items"]
    t = [i["text"] for i in items]
    assert t[0] == "You opened Dwellfox LLC" and "You signed in" in t
    assert "You created the business Dwellfox LLC" in [i["text"] for i in
                                                      client.get(f"/api/businesses/{biz}/activity", headers=h).json()["items"]]
