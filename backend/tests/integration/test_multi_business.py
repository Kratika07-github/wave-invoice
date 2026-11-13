"""Several businesses on one login: each sees only its own data."""

from app.core import email_intake as core
from app.core.config import settings


def second(api, name="Wellaar LLC", currency="USD"):
    r = api.c.post("/api/businesses", json={"name": name, "currency": currency}, headers=api.h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def as_biz(api, biz):
    class B:
        base = f"/api/businesses/{biz}"
        def get(self, p, **k): return api.c.get(self.base + p, headers=api.h, **k)
        def post(self, p, **k): return api.c.post(self.base + p, headers=api.h, **k)
    return B()


def test_list_keeps_order_and_blocks_same_name(api):
    b2 = second(api)
    listed = api.c.get("/api/businesses", headers=api.h).json()
    assert [b["id"] for b in listed] == [api.biz, b2]
    r = api.c.post("/api/businesses", json={"name": " wellaar llc ", "currency": "USD"}, headers=api.h)
    assert r.status_code == 409 and "already have a business" in r.json()["detail"]


def test_data_stays_in_its_business(api):
    c1 = api.customer("Brightline Technologies Inc.")
    inv1 = api.invoice(c1)
    b2 = as_biz(api, second(api))
    assert b2.get("/customers").json() == []
    assert b2.get(f"/customers/{c1}").status_code == 404
    assert b2.get(f"/invoices/{inv1['id']}").status_code == 404
    listed = b2.get("/invoices").json()
    assert (listed if isinstance(listed, list) else listed.get("items", [])) == []
    # Each business numbers its own invoices: the new one starts where the first one did.
    assert b2.get("/invoices/next-number").json()["invoice_number"] == inv1["invoice_number"]
    r = b2.post("/customers", json={"name": "AP", "company": "Brightline Technologies Inc."})
    assert r.status_code == 201
    r = b2.post("/invoices", json={"customer_id": r.json()["id"], "issue_date": "2026-11-02", "due_date": "2026-12-02",
                                   "exchange_rate": "88.5", "currency": "USD", "invoice_number": inv1["invoice_number"],
                                   "line_items": [{"name": "X", "quantity": "1", "unit_price": "1"}]})
    assert r.status_code == 201, r.text  # same number is fine in another business
    found = b2.get("/search", params={"q": "Brightline"}).json()["customers"]
    assert found and all(x["id"] != c1 for x in found)


def test_env_mailbox_belongs_to_the_first_business_only(api, monkeypatch):
    monkeypatch.setattr(settings, "imap_host", "imap.test.example")
    monkeypatch.setattr(settings, "imap_user", "timesheets@dwellfox.example")
    monkeypatch.setattr(settings, "imap_password", "app-password")
    b2 = second(api)
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        import uuid
        assert core.env_mailbox_used(db, uuid.UUID(api.biz)) is True
        assert core.env_mailbox_used(db, uuid.UUID(b2)) is False
