"""Email an invoice from the connected mailbox (SMTP with its app password)."""
import email
import smtplib

import pytest

from test_ai_billing import status, ts_upload, brightline
from test_email_intake import _inbox, box, boxes, nobox  # noqa: F401
from test_notifications import by_kind, no_daily


@pytest.fixture
def sent(monkeypatch):
    from app.core import invoice_email as IE
    out = []
    monkeypatch.setattr(IE, "_smtp_send", lambda box, msg: out.append((box, msg)))
    return out


def plain(api, **kw):
    cid = api.customer("Plain Co", email="ap@plainco.example")
    return api.invoice(cid, **kw)


def test_form_is_filled_from_the_invoice(api, boxes):
    _inbox(api, boxes, "me.books@gmail.com")
    inv = plain(api, po_number="PO-77")
    f = api.get(f"/invoices/{inv['id']}/email").json()
    assert [s["address"] for s in f["senders"]] == ["me.books@gmail.com"] and f["from_id"] == f["senders"][0]["id"]
    assert f["to"] == "ap@plainco.example"
    assert f["subject"].startswith(f"Invoice {inv['invoice_number']} from ")
    assert f"Please find attached invoice {inv['invoice_number']}" in f["message"] and "PO: PO-77" in f["message"]
    assert "Hi Plain Co team," in f["message"] and f["attachment"] == f"{inv['invoice_number']}.pdf"
    assert f["reminder"] is False and f["history"] == []


def test_send_draft_becomes_sent(api, boxes, sent):
    no_daily(api)
    _inbox(api, boxes, "me.books@gmail.com")
    inv = plain(api)
    f = api.get(f"/invoices/{inv['id']}/email").json()
    r = api.post(f"/invoices/{inv['id']}/email", json={"from_id": f["from_id"], "to": ["ap@plainco.example"],
                                                       "cc": ["boss@plainco.example"], "subject": f["subject"], "message": f["message"]})
    assert r.status_code == 200, r.text
    assert r.json()["invoice_status"] == "sent" and r.json()["email"]["status"] == "sent"
    box, msg = sent[0]
    assert box["user"] == "me.books@gmail.com" and box["password"] == "pw"
    assert msg["To"] == "ap@plainco.example" and msg["Cc"] == "boss@plainco.example"
    assert "me.books@gmail.com" in msg["From"]
    parts = list(msg.iter_attachments())
    assert parts[0].get_filename() == f"{inv['invoice_number']}.pdf" and parts[0].get_content().startswith(b"%PDF")
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "sent"
    [n] = by_kind(api, "invoice_emailed")
    assert n["message"].startswith(f"{inv['invoice_number']} emailed to ap@plainco.example")
    # next time: a reminder, and the history shows it
    f2 = api.get(f"/invoices/{inv['id']}/email").json()
    assert f2["reminder"] is True and f2["subject"].startswith("Reminder: Invoice")
    assert f2["history"][0]["to"] == ["ap@plainco.example"] and f2["history"][0]["status"] == "sent"


def test_failures_are_clear_and_change_nothing(api, boxes, monkeypatch):
    from app.core import invoice_email as IE
    no_daily(api)
    _inbox(api, boxes, "me.books@gmail.com")
    inv = plain(api)
    f = api.get(f"/invoices/{inv['id']}/email").json()
    body = {"from_id": f["from_id"], "to": ["ap@plainco.example"], "subject": "s", "message": "m"}

    def boom(box, msg):
        raise IE.EmailError("The mailbox refused the login. Check its app password.")
    monkeypatch.setattr(IE, "_smtp_send", boom)
    r = api.post(f"/invoices/{inv['id']}/email", json=body)
    assert r.status_code == 400 and "app password" in r.json()["detail"]
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "draft"
    assert api.get(f"/invoices/{inv['id']}/email").json()["history"][0]["status"] == "failed"
    assert by_kind(api, "invoice_email_failed")[0]["message"].startswith(f"Couldn't email {inv['invoice_number']}")
    # bad addresses / nothing to send from
    r = api.post(f"/invoices/{inv['id']}/email", json={**body, "to": ["not-an-email"]})
    assert r.status_code == 400 and "isn't an email address" in r.json()["detail"]
    r = api.post(f"/invoices/{inv['id']}/email", json={**body, "from_id": "env"})
    assert r.status_code == 400 and "isn't connected" in r.json()["detail"]


def test_ai_invoice_waiting_for_approval_and_cancelled(api, boxes, sent):
    _inbox(api, boxes, "me.books@gmail.com")
    brightline(api)
    ts_upload(api, "Timesheet_Arjun_Mehta_Oct2026.xlsx")
    api.post("/ai-billing/switch", json={"enabled": True})
    inv = status(api)["last_run"]["created"][0]
    f = api.get(f"/invoices/{inv['invoice_id']}/email").json()
    body = {"from_id": f["from_id"], "to": ["ap@x.example"], "subject": "s", "message": "m"}
    r = api.post(f"/invoices/{inv['invoice_id']}/email", json=body)
    assert r.status_code == 400 and "Approve it first" in r.json()["detail"] and sent == []
    p = plain(api)
    api.post(f"/invoices/{p['id']}/status", json={"status": "sent"})
    api.post(f"/invoices/{p['id']}/status", json={"status": "cancelled"})
    r = api.post(f"/invoices/{p['id']}/email", json=body)
    assert r.status_code == 400 and "cancelled" in r.json()["detail"]


def test_other_business_cant_use_my_mailbox(api, client, boxes, sent):
    from conftest import Api
    _inbox(api, boxes, "me.books@gmail.com")
    mine = api.get(f"/invoices/{plain(api)['id']}/email").json()["from_id"]
    other = Api(client)
    inv = plain(other)
    r = other.post(f"/invoices/{inv['id']}/email", json={"from_id": mine, "to": ["a@b.example"], "subject": "s"})
    assert r.status_code == 400 and sent == []
    assert other.get(f"/invoices/{inv['id']}/email").json()["senders"] == []


# ---------------------------------------------------------------- the SMTP part itself

class FakeSMTP:
    log = []
    fail = None

    def __init__(self, host, port, timeout=None, context=None):
        if FakeSMTP.fail == "unreachable":
            raise OSError(101, "Network is unreachable")
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        FakeSMTP.log.append(("starttls", self.host, self.port))

    def login(self, user, pw):
        if FakeSMTP.fail == "auth":
            raise smtplib.SMTPAuthenticationError(535, b"bad")
        FakeSMTP.log.append(("login", user))

    def send_message(self, msg):
        FakeSMTP.log.append(("send", msg["To"]))


def test_smtp_hosts_ports_and_errors(monkeypatch):
    from email.message import EmailMessage
    from app.core import invoice_email as IE
    monkeypatch.setattr(IE.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(IE.smtplib, "SMTP_SSL", FakeSMTP)
    assert IE.smtp_host_for("imap.gmail.com") == "smtp.gmail.com"
    assert IE.smtp_host_for("imap.zoho.in") == "smtp.zoho.in"
    assert IE.smtp_host_for("imap.example.org") == "smtp.example.org"
    msg = EmailMessage()
    msg["To"] = "a@b.example"
    box = {"host": "imap.gmail.com", "user": "me@gmail.com", "password": "pw"}
    FakeSMTP.log, FakeSMTP.fail = [], None
    IE._smtp_send(box, msg)
    assert FakeSMTP.log == [("starttls", "smtp.gmail.com", 587), ("login", "me@gmail.com"), ("send", "a@b.example")]
    FakeSMTP.fail = "auth"
    with pytest.raises(IE.EmailError, match="app password"):
        IE._smtp_send(box, msg)
    FakeSMTP.fail = "unreachable"
    with pytest.raises(IE.EmailError, match="Render's free plan"):
        IE._smtp_send(box, msg)
    FakeSMTP.fail = None
