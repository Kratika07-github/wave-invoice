"""The notification bell: read / unread, the feed, events where things happen,
the daily checks (once each), and the cron URL."""
from datetime import date, timedelta

import pytest

import fake_llm
from test_ai_billing import BL, OUT, brightline, status, ts_upload
from test_email_intake import CLIENT, _att, _inbox, _mail, box, boxes, check, mail, nobox, turn_on  # noqa: F401


def feed(api, **q):
    r = api.get("/notifications/feed", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def kinds(api, **q):
    return [n["event"] for n in feed(api, limit=100, **q)["items"]]


def by_kind(api, event):
    return [n for n in feed(api, limit=100)["items"] if n["event"] == event]


def no_daily(api):
    """Most tests: today's checks already done, so only the event itself shows."""
    from app.db.session import SessionLocal
    from app.models.business import Business
    db = SessionLocal()
    db.get(Business, __import__("uuid").UUID(api.biz)).notifications_checked_on = date.today()
    db.commit()
    db.close()


def test_ai_billing_tells_once(api):
    no_daily(api)
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv = status(api)["last_run"]["created"][0]
    [n] = by_kind(api, "ai_invoice_ready")
    assert n["invoice_id"] == inv["invoice_id"] and n["read_at"] is None
    assert n["message"].startswith(f"AI made {inv['number']} for {BL}") and "waiting for your approval" in n["message"]
    api.post("/ai-billing/run")  # again: nothing new
    assert len(by_kind(api, "ai_invoice_ready")) == 1


def test_timesheet_problems(api, monkeypatch):
    no_daily(api)
    brightline(api)
    monkeypatch.setitem(fake_llm.REPLIES, "Unknown.xlsx", fake_llm.ts("Zed Nobody", 100, 0, 12, 0))
    ts_upload(api, "Unknown.xlsx", data=(OUT / "Timesheet_Neha_Gupta_Oct2026.xlsx").read_bytes())
    [n] = by_kind(api, "timesheet_needs_input")  # told when read
    assert "Unknown.xlsx" in n["message"] and n["link"] == "/sales/bill-from-timesheets"
    api.post("/ai-billing/switch", json={"enabled": True})  # AI also finds it: not told twice
    assert len(by_kind(api, "timesheet_needs_input")) == 1
    ts_upload(api, "Timesheet_Neha_Gupta_Oct2026.xlsx")  # Neha: no customer / rate either way, told once
    assert len(by_kind(api, "timesheet_needs_input")) + len(by_kind(api, "ai_needs_you")) >= 2
    # uploading by hand isn't news ("received" is for email only)
    assert by_kind(api, "timesheet_received") == []


def test_approve_reject_send_void_say_who(api):
    no_daily(api)
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv = status(api)["last_run"]["created"][0]
    me = api.c.get("/api/auth/me", headers=api.h).json()["email"]
    assert api.post("/ai-billing/approve", json={"invoice_ids": [inv["invoice_id"]]}).status_code == 200
    [n] = by_kind(api, "invoice_approved")
    assert n["message"] == f"{inv['number']} approved by {me}" and n["invoice_id"] == inv["invoice_id"]
    cid = api.customer("Plain Co")
    plain = api.invoice(cid)
    api.post(f"/invoices/{plain['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{plain['id']}/void", json={"reason": "duplicate"})
    assert by_kind(api, "invoice_sent")[0]["message"] == f"{plain['invoice_number']} marked as sent by {me}"
    assert by_kind(api, "invoice_voided")[0]["message"] == f"{plain['invoice_number']} voided by {me}: Duplicate invoice"


def test_reject_and_chat_actions_notify(api):
    no_daily(api)
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv = status(api)["last_run"]["created"][0]
    r = api.post("/assistant/ask", json={"message": f"reject {inv['number']}", "state": {}})
    btn = next(b for b in r.json()["reply"]["buttons"] if b.get("ask", {}).get("intent") == "action_confirm")
    r = api.post("/assistant/ask", json={"ask": btn["ask"], "state": r.json()["state"]})
    assert "rejected" in r.json()["reply"]["text"]
    [n] = by_kind(api, "invoice_rejected")
    assert inv["number"] in n["message"] and "Archive" in n["message"]


def test_read_unread_and_feed(api):
    no_daily(api)
    cid = api.customer("Plain Co")
    for _ in range(3):
        inv = api.invoice(cid)
        api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"})
    f = feed(api)
    assert f["unread"] == 3 and f["total"] == 3 and len(f["items"]) == 3
    first = f["items"][0]
    r = api.post(f"/notifications/{first['id']}/read")
    assert r.status_code == 200 and r.json()["read_at"]
    assert feed(api)["unread"] == 2
    assert len(feed(api, unread_only=True)["items"]) == 2
    assert feed(api, limit=1, offset=1)["items"][0]["id"] == f["items"][1]["id"]
    assert feed(api, group="invoices")["total"] == 3 and feed(api, group="ai")["total"] == 0
    r = api.post("/notifications/read-all")
    assert r.json()["marked"] == 2 and feed(api)["unread"] == 0
    # the old list still works (and now has read_at / link)
    old = api.get("/notifications").json()
    assert len(old) == 3 and all(n["read_at"] for n in old)


def test_other_business_cant_touch(api, client):
    from conftest import Api
    no_daily(api)
    cid = api.customer("Plain Co")
    inv = api.invoice(cid)
    api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"})
    nid = feed(api)["items"][0]["id"]
    other = Api(client)
    no_daily(other)
    assert other.post(f"/notifications/{nid}/read").status_code == 404
    assert feed(other)["total"] == 0
    other.post("/notifications/read-all")
    assert feed(api)["unread"] == 1


def test_daily_checks_once(api, monkeypatch):
    from app.assistant import data as D
    today = date.today()
    cid = api.customer("Plain Co")
    soon = api.invoice(cid, issue_date=(today - timedelta(days=20)).isoformat(), due_date=(today + timedelta(days=2)).isoformat())
    late = api.invoice(cid, issue_date=(today - timedelta(days=40)).isoformat(), due_date=(today - timedelta(days=5)).isoformat())
    far = api.invoice(cid, issue_date=today.isoformat(), due_date=(today + timedelta(days=30)).isoformat())
    draft_late = api.invoice(cid, issue_date=(today - timedelta(days=40)).isoformat(), due_date=(today - timedelta(days=5)).isoformat())
    for i in (soon, late, far):
        api.post(f"/invoices/{i['id']}/status", json={"status": "sent"})
    paid = api.invoice(cid, issue_date=(today - timedelta(days=40)).isoformat(), due_date=(today - timedelta(days=5)).isoformat())
    api.post(f"/invoices/{paid['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{paid['id']}/payments", json={"amount": paid["total"], "method": "upi"})
    monkeypatch.setattr(D, "contract_expiry", lambda db, b, t, days=60, customer_id=None: {
        "soon": [{"what": "PO (PO-1.pdf)", "customer": "Plain Co", "date": "1 Dec 2026", "days": 21}], "past": [], "days": days})
    f = feed(api, limit=100)  # first open today: the checks run
    by = {}
    for n in f["items"]:
        by.setdefault(n["event"], []).append(n)
    assert [n["invoice_id"] for n in by["invoice_due_soon"]] == [soon["id"]]
    assert [n["invoice_id"] for n in by["invoice_overdue"]] == [late["id"]]  # not the draft, not the paid one
    assert "is overdue" in by["invoice_overdue"][0]["message"] and "Plain Co" in by["invoice_overdue"][0]["message"]
    assert by["contract_expiring"][0]["message"] == "PO (PO-1.pdf) for Plain Co ends in 21 days (1 Dec 2026)"
    assert by["contract_expiring"][0]["link"] == "/sales/documents"
    # the invoice itself is not changed
    assert api.get(f"/invoices/{late['id']}").json()["status"] == "sent"
    total = f["total"]
    assert feed(api)["total"] == total  # opened again today: nothing new
    # even if run again by hand (or tomorrow), the same things aren't told twice
    from app.core.notification_checks import run
    from app.db.session import SessionLocal
    from app.models.business import Business
    db = SessionLocal()
    assert run(db, db.get(Business, __import__("uuid").UUID(api.biz)), today) == 0
    db.close()
    assert draft_late


def test_missing_timesheets_after_the_5th(api):
    from app.core.notification_checks import run
    from app.db.session import SessionLocal
    from app.models.business import Business
    no_daily(api)
    brightline(api)  # SOW: Arjun and Kavya, active
    db = SessionLocal()
    b = db.get(Business, __import__("uuid").UUID(api.biz))
    run(db, b, date(2026, 11, 3))  # before the 5th: not chased yet
    db.close()
    no_daily(api)
    assert by_kind(api, "timesheets_missing") == []
    db = SessionLocal()
    run(db, db.get(Business, __import__("uuid").UUID(api.biz)), date(2026, 11, 6))
    db.close()
    no_daily(api)  # opening the bell must not run today's real checks too (from December on, they'd add November)
    [n] = by_kind(api, "timesheets_missing")
    assert n["message"].startswith("2 timesheets for October 2026 not in yet:") and "Arjun" in n["message"]


def test_email_events(api, boxes):
    no_daily(api)
    brightline(api)
    inbox = _inbox(api, boxes)
    m1 = _mail("<t1@x>", "October timesheet", sender="someone@anywhere.example")
    _att(m1, "Timesheet_Arjun_Mehta_Oct2026.xlsx", (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes())
    _att(m1, "menu.csv", b"Item,Price\nTea,20\n")
    inbox[1] = m1.as_bytes()
    check(api)
    [got] = by_kind(api, "timesheet_received")
    assert got["message"] == f"Timesheet received by email: Timesheet_Arjun_Mehta_Oct2026.xlsx ({BL})"
    [nt] = by_kind(api, "email_file_not_taken")
    assert "menu.csv" in nt["message"] and "Bill From Timesheets" in nt["message"]
    check(api)  # read again: nothing new
    assert len(by_kind(api, "timesheet_received")) == 1 and len(by_kind(api, "email_file_not_taken")) == 1


def test_mailbox_error_once_a_day(api, box):
    no_daily(api)
    turn_on(api)
    box["login_fails"] = True
    check(api)
    check(api)
    [n] = by_kind(api, "mailbox_error")
    assert "log in" in n["message"]


def test_cron_url(api, client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "cron_secret", "")
    assert client.post("/api/cron/daily-checks").status_code == 404
    monkeypatch.setattr(settings, "cron_secret", "s3cret")
    assert client.post("/api/cron/daily-checks").status_code == 403
    assert client.post("/api/cron/daily-checks", headers={"X-Cron-Secret": "nope"}).status_code == 403
    from app.api import cron
    seen = []
    monkeypatch.setattr(cron, "run_all", lambda db, today: seen.append(today) or {"businesses": 1, "added": 0})
    r = client.post("/api/cron/daily-checks", headers={"X-Cron-Secret": "s3cret"})
    assert r.status_code == 200 and r.json()["businesses"] == 1 and seen == [date.today()]


def test_run_all_skips_businesses_done_today(api):
    from app.core.notification_checks import run_all
    from app.db.session import SessionLocal
    from app.models.business import Business
    db = SessionLocal()
    db.query(Business).update({Business.notifications_checked_on: date.today()})
    db.commit()
    db.get(Business, __import__("uuid").UUID(api.biz)).notifications_checked_on = None
    db.commit()
    assert run_all(db, date.today())["businesses"] == 1
    assert run_all(db, date.today())["businesses"] == 0
    db.close()


@__import__("pytest").mark.skip(reason="Postgres time zone setting; MongoDB stores UTC")
def test_new_notification_is_now_on_an_ist_database(api):
    from datetime import datetime, timezone
    from sqlalchemy import text
    from app.db.session import engine
    no_daily(api)
    with engine.connect() as c:
        db = c.execute(text("SELECT current_database()")).scalar()  # the test database, whatever it's called
        c.execute(text(f'ALTER DATABASE "{db}" SET timezone TO \'Asia/Kolkata\''))
        c.commit()
    engine.dispose()
    try:
        cid = api.customer("Plain Co")
        inv = api.invoice(cid)
        api.post(f"/invoices/{inv['id']}/status", json={"status": "sent"})
        n = feed(api)["items"][0]
        age = datetime.now(timezone.utc) - datetime.fromisoformat(n["created_at"])
        assert abs(age.total_seconds()) < 120, n["created_at"]
    finally:
        with engine.connect() as c:
            c.execute(text(f'ALTER DATABASE "{db}" RESET timezone'))
            c.commit()
        engine.dispose()
