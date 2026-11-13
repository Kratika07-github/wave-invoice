"""Payment reminders, emailed by themselves once a day."""
import uuid
from datetime import date, timedelta

import pytest

from test_email_intake import _inbox, box, boxes, nobox  # noqa: F401
from test_invoice_email import sent  # noqa: F401
from test_notifications import by_kind, no_daily

T = date.today()


def db_business(api):
    from app.db.session import SessionLocal
    from app.models.business import Business
    db = SessionLocal()
    return db, db.get(Business, uuid.UUID(api.biz))


def run(api, today=T):
    from app.core import payment_reminders as PR
    db, b = db_business(api)
    try:
        return PR.run(db, b, today)
    finally:
        db.close()


def open_invoice(api, due, cid=None, email="ap@plainco.example"):
    cid = cid or api.customer("Plain Co", email=email)
    inv = api.invoice(cid, issue_date=(due - timedelta(days=30)).isoformat(), due_date=due.isoformat())
    api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"})
    return inv


def switch_on(api, boxes, on=(0, 7), started=None):
    _inbox(api, boxes, "me.books@gmail.com")
    f = api.get("/payment-reminders").json()
    r = api.patch("/payment-reminders", json={"enabled": True, "from_id": f["senders"][0]["id"], "cc": "",
                                            "rules": {str(o): o in on for o in (-3, 0, 7, 14, 30)}})
    assert r.status_code == 200, r.text
    if started:
        db, b = db_business(api)
        b.reminders_started_on = started
        db.commit()
        db.close()
    return r.json()


def test_settings(api, boxes):
    f = api.get("/payment-reminders").json()
    assert f["enabled"] is False and [r["offset_days"] for r in f["rules"] if r["enabled"]] == [0, 7]
    r = api.patch("/payment-reminders", json={"enabled": True, "from_id": None, "rules": {"0": True}})
    assert r.status_code == 400 and "Connect a mailbox" in r.json()["detail"]
    s = switch_on(api, boxes, on=(-3, 7))
    assert s["enabled"] and s["started_on"] and [r["offset_days"] for r in s["rules"] if r["enabled"]] == [-3, 7]
    r = api.patch("/payment-reminders", json={"enabled": True, "from_id": s["from_id"], "rules": {str(o): False for o in (-3, 0, 7, 14, 30)}})
    assert r.status_code == 400 and "at least one" in r.json()["detail"]
    r = api.patch("/payment-reminders", json={"enabled": True, "from_id": s["from_id"], "cc": "nope", "rules": {"0": True}})
    assert r.status_code == 400


def test_due_today_goes_once(api, boxes, sent):
    no_daily(api)
    inv = open_invoice(api, T)
    switch_on(api, boxes)
    assert run(api)["sent"] == 1
    box_, msg = sent[0]
    assert msg["To"] == "ap@plainco.example" and msg["Subject"] == f"Invoice {inv['invoice_number']} is due today"
    assert "due today" in msg.get_body().get_content() and list(msg.iter_attachments())[0].get_filename().endswith(".pdf")
    assert run(api)["sent"] == 0 and len(sent) == 1  # never twice
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "sent"  # the invoice isn't changed
    [n] = by_kind(api, "reminder_sent")
    assert n["message"].startswith(f"Reminder emailed for {inv['invoice_number']} (on the due date)")
    r = api.get(f"/invoices/{inv['id']}/reminders").json()
    assert r["history"][0]["status"] == "sent" and r["next"]["label"] == "7 days after the due date"


def test_overdue_and_nothing_older_than_switching_on(api, boxes, sent):
    no_daily(api)
    inv = open_invoice(api, T - timedelta(days=7))  # due-date reminder was a week ago: before switching on
    switch_on(api, boxes)
    assert run(api)["sent"] == 1
    _, msg = sent[0]
    assert msg["Subject"] == f"Invoice {inv['invoice_number']} is 7 days overdue"
    assert "is now 7 days overdue" in msg.get_body().get_content()


def test_two_due_same_day_only_latest_and_late_ones_dropped(api, boxes, sent):
    no_daily(api)
    inv = open_invoice(api, T)  # -3 was 3 days ago (still in the catch-up window), 0 is today
    old = open_invoice(api, T - timedelta(days=9))  # 0 was 9 days ago (too late), 7 was 2 days ago
    switch_on(api, boxes, on=(-3, 0, 7), started=T - timedelta(days=60))
    c = run(api)
    assert c["sent"] == 2 and c["skipped"] == 1
    subjects = sorted(m["Subject"] for _, m in sent)
    assert subjects == sorted([f"Invoice {inv['invoice_number']} is due today", f"Invoice {old['invoice_number']} is 9 days overdue"])
    h = api.get(f"/invoices/{inv['id']}/reminders").json()["history"]
    assert sorted(x["status"] for x in h) == ["sent", "skipped"]


def test_who_gets_nothing(api, boxes, sent):
    no_daily(api)
    cid = api.customer("Plain Co", email="ap@plainco.example")
    paused = open_invoice(api, T, cid)
    api.post(f"/invoices/{paused['id']}/reminders", json={"paused": True})
    paid = open_invoice(api, T, cid)
    api.post(f"/invoices/{paid['id']}/payments", json={"amount": paid["total"], "method": "upi"})
    draft = api.invoice(cid, issue_date=(T - timedelta(days=30)).isoformat(), due_date=T.isoformat())
    void = open_invoice(api, T, cid)
    assert api.post(f"/invoices/{void['id']}/void", json={"reason": "duplicate"}).status_code == 200
    switch_on(api, boxes)
    assert run(api)["sent"] == 0 and sent == []
    r = api.get(f"/invoices/{paused['id']}/reminders").json()
    assert r["paused"] is True and r["next"] is None
    r = api.post(f"/invoices/{paused['id']}/reminders", json={"paused": False}).json()
    assert r["paused"] is False and r["next"]["label"] == "On the due date"
    assert run(api)["sent"] == 1
    assert draft


def test_switched_off_sends_nothing(api, boxes, sent):
    open_invoice(api, T)
    _inbox(api, boxes, "me.books@gmail.com")
    assert run(api)["sent"] == 0 and sent == []


def test_no_email_and_failures_tell_and_try_again(api, boxes, monkeypatch):
    from app.core import invoice_email as IE
    no_daily(api)
    noemail = open_invoice(api, T, api.customer("No Mail Co"))
    switch_on(api, boxes)
    attempts = []

    def boom(box, msg):
        attempts.append(msg["To"])
        raise IE.EmailError("Couldn't reach the mail server (smtp.gmail.com).")
    monkeypatch.setattr(IE, "_smtp_send", boom)
    ok = open_invoice(api, T)
    c = run(api)
    assert c["failed"] == 2 and c["sent"] == 0 and attempts == ["ap@plainco.example"]
    msgs = [n["message"] for n in by_kind(api, "invoice_email_failed")]
    assert any("no email for No Mail Co" in m for m in msgs) and any("Couldn't email the reminder" in m for m in msgs)
    # tomorrow it's tried again (a reminder is good for 3 days)
    monkeypatch.setattr(IE, "_smtp_send", lambda box, msg: attempts.append(("ok", msg["To"])))
    c = run(api, T + timedelta(days=1))
    assert c["sent"] == 1 and attempts[-1] == ("ok", "ap@plainco.example")
    assert noemail and ok


def test_run_now_and_daily_runner(api, boxes, sent):
    from app.core import payment_reminders as PR
    no_daily(api)
    r = api.post("/payment-reminders/run")
    assert r.status_code == 400
    open_invoice(api, T)
    switch_on(api, boxes)
    db, b = db_business(api)
    b.reminders_last_run = T
    db.commit()
    from app.models.business import Business
    db.query(Business).filter(Business.id != b.id).update({Business.reminders_enabled: False})
    db.commit()
    assert PR.run_all_due(db, T)["businesses"] == 0  # already ran today
    db.close()
    r = api.post("/payment-reminders/run")
    assert r.status_code == 200 and r.json()["sent"] == 1


def test_compose_before_due():
    from app.core.payment_reminders import compose, label_of
    from app.models.business import Business
    from app.models.invoice import Invoice
    from app.models.reminder import ReminderRule
    inv = Invoice(invoice_number="INV-9", total=1000, amount_paid=400, currency="USD", due_date=T + timedelta(days=3), po_number="PO-1")
    s, m = compose(Business(name="Demo Co"), inv, None, ReminderRule(offset_days=-3), T)
    assert s.startswith("Reminder: Invoice INV-9 is due on") and "USD 600.00" in m and "PO: PO-1" in m and m.endswith("Demo Co")
    assert label_of(-3) == "3 days before the due date" and label_of(1) == "1 day after the due date"


def test_chat_tells_how_reminders_work(api, boxes):
    from test_assistant import ask
    r = ask(api, "send reminder to plain co")
    assert r["intent"] == "action_request" and "Payment reminders are **off**" in r["reply"]["text"]
    switch_on(api, boxes)
    r = ask(api, "send reminders")
    assert "Payment reminders are **on**" in r["reply"]["text"] and "me.books@gmail.com" in r["reply"]["text"]


def test_archived_customer_gets_no_reminders_until_restored(api, boxes, sent):
    no_daily(api)
    inv = open_invoice(api, T)
    cid = inv["customer_id"]
    switch_on(api, boxes)
    assert api.post(f"/customers/{cid}/archive").status_code == 200
    r = api.get(f"/invoices/{inv['id']}/reminders").json()
    assert r["customer_archived"] is True and r["next"] is None
    assert run(api)["sent"] == 0 and sent == []
    api.post(f"/customers/{cid}/restore")
    r = api.get(f"/invoices/{inv['id']}/reminders").json()
    assert r["customer_archived"] is False and r["next"]["label"] == "On the due date"
    assert run(api)["sent"] == 1
