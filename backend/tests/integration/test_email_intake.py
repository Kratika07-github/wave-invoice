"""Timesheets by email (IMAP), with a fake mail server."""
from email.message import EmailMessage
from pathlib import Path

import pytest

import fake_llm
from app.core import email_intake as core
from app.core.config import settings

OUT = Path(__file__).parent / "files"
BL = "Brightline Technologies Inc."
CLIENT = "ops@client.example"


class FakeIMAP:
    def __init__(self, box):
        self.box = box

    def select(self, mailbox, readonly=False):
        assert readonly, "the folder must be opened read-only"
        self.box["selected"] = mailbox
        ok = mailbox in ('"Timesheets"', '"INBOX"') or mailbox in self.box.get("labels", set())
        return ("OK", [b"1"]) if ok else ("NO", [b"no such folder"])

    def create(self, mailbox):
        if self.box.get("no_create"):
            return ("NO", [b"not allowed"])
        self.box.setdefault("created", []).append(mailbox)
        self.box["labels"] = self.box.get("labels", set()) | {mailbox}
        return ("OK", [b"created"])

    def response(self, code):
        if code == "UIDNEXT":
            return (code, [str(max(self.box["mails"], default=0) + 1).encode()] if self.box.get("uidnext", True) else [None])
        return (code, [str(self.box["validity"]).encode()])

    def uid(self, cmd, *args):
        args = [a for a in args if a is not None]
        uids = sorted(self.box["mails"])
        if cmd == "SEARCH":
            if args[0] == "SINCE":
                recent = [u for u in uids if u not in self.box.get("old", ())]
                return ("OK", [" ".join(map(str, recent)).encode()])
            if args[0] == "ALL":
                return ("OK", [" ".join(map(str, uids)).encode()])
            lo = int(args[1].split(":")[0])
            hits = [u for u in uids if u >= lo] or uids[-1:]  # like a real server: "N:*" always returns the last one
            return ("OK", [" ".join(map(str, hits)).encode()])
        if cmd == "FETCH":
            assert "PEEK" in args[1], "reading must not mark mails as read"
            u = int(args[0])
            raw = self.box["mails"][u]
            if "HEADER" in args[1]:
                self.box["headers"].append(u)
                head = raw.split(b"\n\n", 1)[0] + b"\n\n"
                return ("OK", [(f"{u} (UID {u} RFC822.SIZE {self.box.get('size', len(raw))} BODY[HEADER] {{1}}".encode(), head), b")"])
            if u in self.box.get("fail", set()):
                self.box["fail"].discard(u)
                return ("NO", [b"temporary failure"])
            self.box["fetched"].append(u)
            return ("OK", [(f"{u} (UID {u} BODY[] {{1}}".encode(), raw), b")"])
        raise AssertionError(cmd)

    def logout(self):
        pass


PASS = "mx.test.example; dkim=pass header.d=client.example; spf=pass smtp.mailfrom=ops@client.example; dmarc=pass header.from=client.example"


def mail(files, sender=CLIENT, msg_id=None, auth=PASS, forwarded=False, logo=True):
    m = EmailMessage()
    m["From"] = f"Client Ops <{sender}>"
    m["To"] = "timesheets@dwellfox.example"
    m["Subject"] = "October timesheets"
    m["Date"] = "Fri, 30 Oct 2026 10:00:00 +0530"
    m["Message-ID"] = msg_id or f"<{abs(hash((tuple(files), sender, auth)))}@client.example>"
    if auth:
        m["Authentication-Results"] = auth
    m.set_content("Please find the timesheets attached.")
    if logo:
        m.add_attachment(b"\x89PNG" + b"0" * 2000, maintype="image", subtype="png", filename="logo.png")
    target = m
    if forwarded:
        inner = EmailMessage()
        inner["From"] = "consultant@elsewhere.example"
        inner["Subject"] = "timesheet"
        inner.set_content("see attached")
        target = inner
    for name in files:
        data = (OUT / name).read_bytes() if (OUT / name).exists() else b"zip-bytes"
        target.add_attachment(data, maintype="application", subtype="octet-stream", filename=name.split("/")[-1])
    if forwarded:
        m.add_attachment(inner)
    return m.as_bytes()


@pytest.fixture()
def box(monkeypatch):
    b = {"mails": {}, "validity": 7, "fetched": [], "headers": [], "login_fails": False, "logins": []}
    monkeypatch.setattr(settings, "imap_host", "imap.test.example")
    monkeypatch.setattr(settings, "imap_user", "timesheets@dwellfox.example")
    monkeypatch.setattr(settings, "imap_password", "app-password")
    monkeypatch.setattr(settings, "imap_folder", "Timesheets")
    from cryptography.fernet import Fernet
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())

    def connect(mailbox):
        b["logins"].append((mailbox["user"], mailbox["password"], mailbox["host"]))
        if b["login_fails"] or mailbox["password"] == "wrong":
            raise core.IntakeError("Couldn't log in to the mailbox.")
        return FakeIMAP(b)

    monkeypatch.setattr(core, "_connect", connect)
    monkeypatch.setattr(core, "start_poller", lambda: None)
    # the test database is shared: one mailbox may feed only one business
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailIntake
    db = SessionLocal()
    db.query(EmailIntake).update({EmailIntake.enabled: False})
    from app.models.email_intake import EmailMailbox
    db.query(EmailMailbox).delete()
    db.commit()
    db.close()
    return b


def brightline(api):
    cid = api.customer(BL)
    files = [("files", ("Brightline_SOW_Arjun_Kavya.pdf", (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes()))]
    assert api.post(f"/customers/{cid}/documents", files=files).status_code == 201
    return cid


def turn_on(api, senders=("@client.example",), **extra):
    r = api.patch("/email-intake", json={"enabled": True, "allowed_senders": list(senders), **extra})
    assert r.status_code == 200, r.text
    return r.json()


def check(api):
    r = api.post("/email-intake/check")
    assert r.status_code == 200, r.text
    return r.json()


def listed(api):
    return api.get("/billing-run/documents").json()


# ---------------------------------------------------------------- unit


def test_sender_rules():
    assert core.normalize_sender_rule(" Ops@Client.Example ") == "ops@client.example"
    assert core.normalize_sender_rule("client.example") == "@client.example"
    assert core.normalize_sender_rule("@client.example") == "@client.example"
    assert core.normalize_sender_rule("not an email") is None
    rules = ["@client.example", "me@gmail.com"]
    assert core.sender_allowed("anyone@client.example", rules)
    assert core.sender_allowed("ME@gmail.com", rules)
    assert not core.sender_allowed("other@gmail.com", rules)
    assert not core.sender_allowed("x@evil-client.example", rules)
    assert not core.sender_allowed("x@sub.client.example", rules)


# ---------------------------------------------------------------- API


def test_needs_a_mailbox_to_turn_on(api):
    s = api.get("/email-intake").json()
    assert s["configured"] is False and s["enabled"] is False
    r = api.patch("/email-intake", json={"enabled": True})
    assert r.status_code == 400 and "Connect a mailbox" in r.text


def test_bad_sender_is_refused(api, box):
    r = api.patch("/email-intake", json={"allowed_senders": ["ok@x.example", "nope"]})
    assert r.status_code == 400 and "nope" in r.text


def test_emailed_timesheet_becomes_ai_invoice(api, box):
    brightline(api)
    api.post("/ai-billing/switch", json={"enabled": True})
    s = turn_on(api)
    assert s["mailbox"] == "timesheets@dwellfox.example" and s["folder"] == "Timesheets"
    box["mails"][11] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx", "old.zip"])
    r = check(api)
    assert r["new_files"] == 2 and r["last_error"] is None and r["last_checked_at"]
    [m] = r["recent"]
    assert m["status"] == "taken" and m["sender"] == CLIENT
    results = {f["filename"]: f["result"] for f in m["files"]}
    assert results == {"Timesheet_Arjun_Mehta_Oct2026.xlsx": "taken", "Timesheet_Kavya_Rao_Oct2026.xlsx": "taken",
                       "old.zip": "skipped"}  # the logo isn't even listed
    docs = listed(api)
    assert {d["original_filename"] for d in docs} == {"Timesheet_Arjun_Mehta_Oct2026.xlsx", "Timesheet_Kavya_Rao_Oct2026.xlsx"}
    assert all(d["source"] == "email" and d["email_from"] == CLIENT and d["customer_name"] == BL for d in docs)
    # AI billing picked them up: one Brightline invoice waiting for approval
    run = api.get("/ai-billing").json()["last_run"]
    assert len(run["created"]) == 1
    inv = api.get(f"/invoices/{run['created'][0]['invoice_id']}").json()
    assert inv["fill_source"]["ai"]["awaiting_approval"] is True
    # read again: nothing new, the mail isn't fetched twice
    r = check(api)
    assert r["new_files"] == 0 and box["fetched"] == [11]


def test_sender_not_allowed_or_not_verified_is_ignored(api, box):
    turn_on(api)
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], sender="someone@gmail.com")
    box["mails"][2] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], auth="mx.google.com; spf=fail; dmarc=fail")
    box["mails"][3] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], auth=None)  # no sender check recorded
    r = check(api)
    assert r["new_files"] == 0 and listed(api) == []
    reasons = " | ".join(m["reason"] for m in r["recent"])
    assert "DMARC" in reasons and "allowed senders" in reasons and "recorded no sender check" in reasons
    assert all(m["status"] == "ignored" for m in r["recent"])
    assert box["fetched"] == []  # only headers were downloaded


def test_verified_sender_passes(api, box):
    turn_on(api)
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"],
                           auth="mx.google.com; dkim=pass header.i=@client.example; spf=pass; dmarc=pass")
    assert check(api)["new_files"] == 1


def test_same_file_twice_is_taken_once(api, box):
    turn_on(api)
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<a@client.example>")
    box["mails"][2] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<b@client.example>")  # sent again
    r = check(api)
    assert r["new_files"] == 1
    again = next(m for m in r["recent"] if m["status"] == "no_files")
    assert "already came in" in again["files"][0]["reason"]
    # deleted on the page -> the same file can come again
    [d] = listed(api)
    assert api.delete(f"/billing-run/documents/{d['id']}").status_code == 204
    box["mails"][3] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<c@client.example>")
    assert check(api)["new_files"] == 1


def test_forwarded_mail_attachments_are_found(api, box):
    turn_on(api)
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], forwarded=True)
    assert check(api)["new_files"] == 1


def test_documents_skipped_unless_wanted(api, box):
    sc = api.customer("Softcom Systems, Inc.")
    turn_on(api)
    box["mails"][1] = mail(["Dwellfox LLC_Priya Nair_PO.pdf"], msg_id="<po1@client.example>")
    r = check(api)
    assert r["new_files"] == 0 and "Documents page" in r["recent"][0]["files"][0]["reason"]
    # turned on: filed on the Documents page under its customer, not on Bill from Timesheets
    turn_on(api, include_documents=True)
    box["mails"][2] = mail(["Dwellfox LLC_Priya Nair_PO.pdf"], msg_id="<po2@client.example>")
    assert check(api)["new_files"] == 1
    assert listed(api) == []
    docs = api.get(f"/customers/{sc}/documents").json()
    assert [d["original_filename"] for d in docs] == ["Dwellfox LLC_Priya Nair_PO.pdf"]


def test_not_a_timesheet_is_dropped(api, box):
    turn_on(api)
    # name looks like a timesheet attachment, but the AI says it's something else
    data = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()
    box["mails"][1] = mail([], logo=False)
    from email import message_from_bytes, policy
    m = message_from_bytes(box["mails"][1], policy=policy.default)
    m.add_attachment(data, maintype="application", subtype="octet-stream", filename="Invoice_copy.xlsx")
    box["mails"][1] = m.as_bytes()
    r = check(api)
    assert r["new_files"] == 1
    assert listed(api) == []
    f = api.get("/email-intake").json()["recent"][0]["files"][0]
    assert f["result"] == "skipped" and "isn't a timesheet" in f["reason"]


def test_mailbox_problems_are_shown(api, box):
    turn_on(api)
    box["login_fails"] = True
    r = check(api)
    assert "log in" in r["last_error"]
    box["login_fails"] = False
    from app.core.config import settings as s
    s.imap_folder = "Missing"
    r = check(api)
    assert "wasn't found" in r["last_error"]
    s.imap_folder = "Timesheets"
    r = check(api)
    assert r["last_error"] is None


def test_first_check_takes_only_recent_and_new_ones_after(api, box):
    turn_on(api)
    box["mails"][5] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<x1@client.example>")
    assert check(api)["new_files"] == 1
    box["mails"][9] = mail(["Timesheet_Kavya_Rao_Oct2026.xlsx"], msg_id="<x2@client.example>")
    assert check(api)["new_files"] == 1
    assert box["fetched"] == [5, 9]


def test_one_mailbox_one_business(api, box, client):
    from conftest import Api
    turn_on(api)
    other = Api(client)
    r = other.patch("/email-intake", json={"enabled": True, "allowed_senders": ["@x.example"]})
    assert r.status_code == 409


def test_check_needs_switch_on(api, box):
    assert api.post("/email-intake/check").status_code == 400


# ---------------------------------------------------------------- review fixes


def test_verification_uses_only_the_top_header_and_from_domain():
    from email import message_from_bytes, policy
    def v(*auth, sender=CLIENT):
        m = EmailMessage()
        m["From"] = sender
        for a in auth:
            m["Authentication-Results"] = a
        m.set_content("x")
        return core.verification_problem(message_from_bytes(m.as_bytes(), policy=policy.default))
    assert v("mx.google.com; spf=fail smtp.mailfrom=client.example",
             "attacker.example; dkim=pass header.d=attacker.example")  # a lower header can't vouch
    assert v("mx.google.com; dkim=pass header.d=attacker.example; dmarc=none")  # DKIM for another domain
    assert v("mx.google.com; dkim=pass header.i=@client.example; dmarc=none") is None
    assert v("mx.google.com; spf=pass smtp.mailfrom=bounce@mail.client.example") is None
    assert v("mx.google.com; dmarc=pass header.from=client.example") is None


def test_first_check_with_nothing_recent_never_reads_old_mail(api, box):
    turn_on(api)
    box["old"] = {1, 2, 3}
    for u in (1, 2, 3):
        box["mails"][u] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id=f"<old{u}@client.example>")
    assert check(api)["new_files"] == 0
    assert check(api)["new_files"] == 0 and box["fetched"] == []
    box["mails"][4] = mail(["Timesheet_Kavya_Rao_Oct2026.xlsx"], msg_id="<new@client.example>")
    assert check(api)["new_files"] == 1 and box["fetched"] == [4]


def test_bad_mail_from_anyone_never_blocks_the_mailbox(api, box):
    turn_on(api)
    m = EmailMessage()
    m["From"] = "x@spam.example"
    m["Subject"] = "=?utf-8?b?AA==?="
    m["Message-ID"] = "<evil\x00@spam.example>"
    m.set_content("x")
    box["mails"][1] = m.as_bytes()
    box["mails"][2] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<good@client.example>")
    r = check(api)
    assert r["last_error"] is None and r["new_files"] == 1
    assert check(api)["new_files"] == 0


def test_download_failure_is_retried(api, box):
    turn_on(api)
    box["mails"][2] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<t2@client.example>")
    box["fail"] = {2}
    r = check(api)
    assert r["new_files"] == 0 and "tried again" in r["last_error"]
    r = check(api)
    assert r["new_files"] == 1 and r["last_error"] is None


def test_timesheet_mentioning_work_order_is_kept_for_the_ai(api, box):
    turn_on(api)
    csv = b"Work Order: WO-4500123\nConsultant,Date,Hours\nArjun Mehta,2026-10-01,8\n"
    m = EmailMessage()
    m["From"], m["Message-ID"], m["Authentication-Results"] = CLIENT, "<wo@client.example>", PASS
    m.set_content("x")
    m.add_attachment(csv, maintype="text", subtype="csv", filename="Arjun_Oct2026.csv")
    box["mails"][1] = m.as_bytes()
    assert check(api)["new_files"] == 1
    assert "Arjun_Oct2026.csv" in fake_llm.CALLS  # the AI decided, not the opening line


def test_inline_phone_photo_is_taken_but_logo_is_not(api, box):
    turn_on(api)
    m = EmailMessage()
    m["From"], m["Message-ID"], m["Authentication-Results"] = CLIENT, "<photo@client.example>", PASS
    m.set_content("see photo")
    m.add_related(b"\xff\xd8\xff\xe0" + b"1" * 400_000, maintype="image", subtype="jpeg", cid="<img1@x>",
                  filename="IMG_0001.jpeg", disposition="inline")
    m.add_related(b"\x89PNG" + b"0" * 8000, maintype="image", subtype="png", cid="<logo@x>", filename="logo.png",
                  disposition="inline")
    box["mails"][1] = m.as_bytes()
    r = check(api)
    assert [f["filename"] for f in r["recent"][0]["files"]] == ["IMG_0001.jpeg"]


def test_same_file_twice_in_one_mail_taken_once(api, box):
    turn_on(api)
    data = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()
    m = EmailMessage()
    m["From"], m["Message-ID"], m["Authentication-Results"] = CLIENT, "<dup@client.example>", PASS
    m.set_content("x")
    m.add_attachment(data, maintype="application", subtype="octet-stream", filename="Timesheet_Arjun_Mehta_Oct2026.xlsx")
    m.add_attachment(data, maintype="application", subtype="octet-stream", filename="Timesheet_Arjun_Mehta_Oct2026 (1).xlsx")
    box["mails"][1] = m.as_bytes()
    r = check(api)
    assert r["new_files"] == 1 and "attached twice" in r["recent"][0]["files"][1]["reason"]


def test_no_ai_key_takes_only_files_named_like_timesheets(api, box, monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    turn_on(api)
    m = EmailMessage()
    m["From"], m["Message-ID"], m["Authentication-Results"] = CLIENT, "<n@client.example>", PASS
    m.set_content("x")
    m.add_attachment((OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes(), maintype="application", subtype="pdf",
                     filename="Newsletter_October.pdf")
    m.add_attachment((OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes(), maintype="application",
                     subtype="octet-stream", filename="Timesheet_Arjun_Mehta_Oct2026.xlsx")
    box["mails"][1] = m.as_bytes()
    r = check(api)
    assert r["new_files"] == 1
    assert [d["original_filename"] for d in listed(api)] == ["Timesheet_Arjun_Mehta_Oct2026.xlsx"]


def test_too_big_mail_is_not_downloaded(api, box):
    turn_on(api)
    box["size"] = 70 * 1024 * 1024
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
    r = check(api)
    assert r["new_files"] == 0 and "bigger than 60 MB" in r["recent"][0]["reason"] and box["fetched"] == []


def test_switching_back_on_skips_the_backlog(api, box):
    turn_on(api)
    check(api)
    api.patch("/email-intake", json={"enabled": False})
    box["old"] = {1}
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<while-off@client.example>")
    turn_on(api)
    assert check(api)["new_files"] == 0 and box["fetched"] == []


def test_check_now_and_poller_never_read_the_same_mail_twice(api, box):
    import threading
    turn_on(api)
    biz = api.biz
    import uuid as _uuid
    with core._check_lock(_uuid.UUID(biz)) as free:
        assert free
        # meanwhile another check (other worker / poller) is refused, not run twice
        box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
        out = {}
        t = threading.Thread(target=lambda: out.update(core.check_mailbox(_uuid.UUID(biz))))
        t.start(); t.join()
        assert out["busy"] is True
    assert check(api)["new_files"] == 1


def test_folder_name_with_non_ascii_letters():
    assert core.imap_utf7("Timesheets") == "Timesheets"
    assert core.imap_utf7("Rechnungen & Zeit") == "Rechnungen &- Zeit"
    assert core.imap_utf7("Zeiterfassung ä") == "Zeiterfassung &AOQ-"


def test_files_left_half_read_are_read_again(api, box, monkeypatch):
    import uuid as _uuid
    from datetime import datetime, timedelta, timezone
    from app.db.session import SessionLocal
    from app.models.customer_document import CustomerDocument
    turn_on(api)
    box["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
    monkeypatch.setattr(core, "process_documents", lambda ids: None)  # backend "restarted" before reading
    import app.api.email_intake as ei
    monkeypatch.setattr(ei.intake_core, "process_documents", lambda ids: None)
    check(api)
    db = SessionLocal()
    d = db.query(CustomerDocument).filter(CustomerDocument.business_id == _uuid.UUID(api.biz)).one()
    assert d.status == "processing"
    d.updated_at = datetime.now(timezone.utc) - timedelta(minutes=20)
    db.commit()
    assert core.stuck_documents(_uuid.UUID(api.biz)) == [d.id]
    db.close()


# ---------------------------------------------------------------- connect in the app


@pytest.fixture()
def nobox(box, monkeypatch):
    """No mailbox in .env: only the one connected in the app."""
    monkeypatch.setattr(settings, "imap_host", "")
    monkeypatch.setattr(settings, "imap_user", "")
    monkeypatch.setattr(settings, "imap_password", "")
    return box


def connect(api, email="kratika.timesheets@gmail.com", password="abcd efgh ijkl mnop", **extra):
    return api.post("/email-intake/connect", json={"email": email, "password": password, **extra})


def test_connect_mailbox_in_the_app(api, nobox):
    r = connect(api)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["source"] == "app" and s["mailbox"] == "kratika.timesheets@gmail.com" and s["enabled"] is True
    assert s["server"] == "imap.gmail.com" and s["folder"] == "INBOX"  # the whole inbox by default
    assert "abcd" not in r.text  # never sent back
    # Gmail's spaces are dropped; the login was really tried before saving
    assert nobox["logins"][-1] == ("kratika.timesheets@gmail.com", "abcdefghijklmnop", "imap.gmail.com")
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailMailbox
    import uuid as _uuid
    db = SessionLocal()
    row = db.query(EmailMailbox).filter(EmailMailbox.business_id == _uuid.UUID(api.biz)).one()
    assert row.password_enc and "abcdefghijklmnop" not in row.password_enc  # stored encrypted
    db.close()
    # and it is used for checks
    api.patch("/email-intake", json={"allowed_senders": ["@client.example"]})
    nobox["mails"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"])
    assert check(api)["new_files"] == 1
    assert nobox["logins"][-1][1] == "abcdefghijklmnop"


def test_connect_refuses_bad_details(api, nobox):
    assert "Couldn't log in" in connect(api, password="wrong").json()["detail"]
    assert connect(api, email="me@outlook.com").status_code == 400
    r = connect(api, email="hr@ziventra.example")
    assert r.status_code == 400 and "mail server" in r.json()["detail"]
    assert connect(api, email="hr@ziventra.example", server="imap.gmail.com").status_code == 200
    nobox["no_create"] = True
    assert "wasn't found" in connect(api, folder="Missing").json()["detail"]
    nobox["no_create"] = False
    assert api.get("/email-intake").json()["mailbox"] == "hr@ziventra.example"  # failed tries changed nothing


def test_secret_key_comes_from_jwt_secret_unless_set(monkeypatch):
    from app.core import secret_box
    monkeypatch.setattr(settings, "encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret_key", "change-me-in-.env")
    with pytest.raises(secret_box.SecretError, match="JWT_SECRET_KEY"):
        secret_box.seal("x")
    monkeypatch.setattr(settings, "jwt_secret_key", "a-real-secret-123")
    token = secret_box.seal("abcd")
    assert token != "abcd" and secret_box.unseal(token) == "abcd"
    monkeypatch.setattr(settings, "jwt_secret_key", "another-secret")
    with pytest.raises(secret_box.SecretError, match="connect the mailbox again"):
        secret_box.unseal(token)


def test_changed_secret_asks_to_reconnect(api, nobox, monkeypatch):
    from cryptography.fernet import Fernet
    connect(api)
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    r = check(api)
    assert "connect the mailbox again" in r["last_error"]


def test_disconnect_forgets_the_password(api, nobox):
    connect(api)
    [m] = api.get("/email-intake").json()["mailboxes"]
    s = api.delete(f"/email-intake/mailboxes/{m['id']}").json()
    assert s["configured"] is False and s["enabled"] is False and s["mailbox"] is None and s["mailboxes"] == []
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailMailbox
    import uuid as _uuid
    db = SessionLocal()
    assert db.query(EmailMailbox).filter(EmailMailbox.business_id == _uuid.UUID(api.biz)).count() == 0
    db.close()


def test_same_mailbox_cannot_feed_two_businesses(api, nobox, client):
    from conftest import Api
    assert connect(api).status_code == 200
    other = Api(client)
    r = other.post("/email-intake/connect", json={"email": "kratika.timesheets@gmail.com", "password": "x y"})
    assert r.status_code == 409
    assert other.post("/email-intake/connect", json={"email": "other.box@gmail.com", "password": "x"}).status_code == 200


def test_check_interval_can_be_chosen(api, box):
    s = turn_on(api)
    assert s["poll_minutes"] == 3 and s["poll_choices"] == [1, 3, 5, 10, 15, 30]
    assert api.patch("/email-intake", json={"poll_minutes": 7}).status_code == 400
    assert api.patch("/email-intake", json={"poll_minutes": 10}).json()["poll_minutes"] == 10


def test_poller_checks_each_mailbox_when_its_time_is_up(api, box, monkeypatch):
    import uuid as _uuid
    from datetime import datetime, timedelta, timezone
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailIntake
    turn_on(api)
    api.patch("/email-intake", json={"poll_minutes": 5})
    checked = []
    monkeypatch.setattr(core, "check_mailbox", lambda b: checked.append(b) or {"documents": [], "busy": False})
    monkeypatch.setattr(core, "process_documents", lambda ids: None)
    db = SessionLocal()
    row = db.query(EmailIntake).filter(EmailIntake.business_id == _uuid.UUID(api.biz)).one()
    row.last_checked_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    db.commit()
    core.poll_once()
    assert _uuid.UUID(api.biz) not in checked  # 2 of 5 minutes: not yet
    row.last_checked_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.commit()
    db.close()
    core.poll_once()
    assert _uuid.UUID(api.biz) in checked


# ---------------------------------------------------------------- several mailboxes


class MultiIMAP(FakeIMAP):
    """Each mailbox has its own mails: box["boxes"][address] = {uid: raw}."""
    def __init__(self, box, user):
        super().__init__({**box, "mails": box["boxes"].setdefault(user, {})})
        self.shared = box

    def uid(self, cmd, *args):
        out = super().uid(cmd, *args)
        if cmd == "FETCH" and "HEADER" not in args[1]:
            self.shared["fetched"].append((self.box["user"], int(args[0])))
        return out


@pytest.fixture()
def boxes(nobox, monkeypatch):
    nobox["boxes"] = {}
    def connect_(mailbox):
        nobox["logins"].append((mailbox["user"], mailbox["password"], mailbox["host"]))
        if mailbox["password"] == "wrong":
            raise core.IntakeError("Couldn't log in to the mailbox.")
        m = MultiIMAP(nobox, mailbox["user"])
        m.box["user"] = mailbox["user"]
        return m
    monkeypatch.setattr(core, "_connect", connect_)
    return nobox


def test_two_mailboxes_both_read(api, boxes):
    assert connect(api, email="first@gmail.com").status_code == 200
    s = connect(api, email="second@zoho.com", password="pw2").json()
    assert [m["address"] for m in s["mailboxes"]] == ["first@gmail.com", "second@zoho.com"]
    assert s["mailboxes"][1]["server"] == "imap.zoho.com"
    api.patch("/email-intake", json={"allowed_senders": ["@client.example"]})
    boxes["boxes"]["first@gmail.com"][1] = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<m1@client.example>")
    boxes["boxes"]["second@zoho.com"][1] = mail(["Timesheet_Kavya_Rao_Oct2026.xlsx"], msg_id="<m2@client.example>")
    r = check(api)
    assert r["new_files"] == 2 and r["last_error"] is None
    assert {m["mailbox"] for m in r["recent"]} == {"first@gmail.com", "second@zoho.com"}
    assert {d["original_filename"] for d in listed(api)} == {"Timesheet_Arjun_Mehta_Oct2026.xlsx",
                                                             "Timesheet_Kavya_Rao_Oct2026.xlsx"}
    assert all(m["last_checked_at"] for m in api.get("/email-intake").json()["mailboxes"])


def test_one_broken_mailbox_doesnt_stop_the_others(api, boxes):
    connect(api, email="first@gmail.com")
    connect(api, email="second@gmail.com")
    api.patch("/email-intake", json={"allowed_senders": ["@client.example"]})
    boxes["boxes"]["second@gmail.com"][1] = mail(["Timesheet_Kavya_Rao_Oct2026.xlsx"], msg_id="<k@client.example>")
    from app.core.config import settings as st
    real = core._connect
    core._connect = lambda mb: (_ for _ in ()).throw(core.IntakeError("Couldn't log in to the mailbox.")) \
        if mb["user"] == "first@gmail.com" else real(mb)
    try:
        r = check(api)
    finally:
        core._connect = real
    assert r["new_files"] == 1 and r["last_error"].startswith("first@gmail.com: Couldn't log in")
    errs = {m["address"]: m["last_error"] for m in r["mailboxes"]}
    assert errs["first@gmail.com"] and errs["second@gmail.com"] is None


def test_same_mail_in_two_mailboxes_taken_once(api, boxes):
    connect(api, email="first@gmail.com")
    connect(api, email="second@gmail.com")
    api.patch("/email-intake", json={"allowed_senders": ["@client.example"]})
    raw = mail(["Timesheet_Arjun_Mehta_Oct2026.xlsx"], msg_id="<cc@client.example>")  # CC'd to both
    boxes["boxes"]["first@gmail.com"][1] = raw
    boxes["boxes"]["second@gmail.com"][1] = raw
    assert check(api)["new_files"] == 1 and len(listed(api)) == 1


def test_reconnecting_updates_instead_of_adding(api, boxes):
    connect(api, email="first@gmail.com")
    s = connect(api, email="FIRST@gmail.com", password="new pass").json()
    assert [m["address"] for m in s["mailboxes"]] == ["first@gmail.com"]
    assert boxes["logins"][-1][1] == "newpass"


def test_mailbox_limit(api, boxes, monkeypatch):
    monkeypatch.setattr(core, "MAX_MAILBOXES", 2)
    assert connect(api, email="a1@gmail.com").status_code == 200
    assert connect(api, email="a2@gmail.com").status_code == 200
    r = connect(api, email="a3@gmail.com")
    assert r.status_code == 400 and "up to 2" in r.json()["detail"]
    assert connect(api, email="a2@gmail.com", password="changed").status_code == 200  # updating is fine


def test_removing_one_mailbox_keeps_the_rest(api, boxes):
    connect(api, email="first@gmail.com")
    s = connect(api, email="second@gmail.com").json()
    first = next(m for m in s["mailboxes"] if m["address"] == "first@gmail.com")
    s = api.delete(f"/email-intake/mailboxes/{first['id']}").json()
    assert [m["address"] for m in s["mailboxes"]] == ["second@gmail.com"] and s["enabled"] is True



def test_missing_label_is_created_on_connect(api, nobox):
    r = connect(api, folder="Office Timesheets")
    assert r.status_code == 200 and r.json()["label_created"] is True
    assert nobox["created"] == ['"Office Timesheets"']
    r = connect(api, folder="Office Timesheets")  # now it exists
    assert r.json()["label_created"] is False


# ---------------------------------------------------------------- whole inbox ("smart")


from app.core import timesheet_detect as td


def _att(m, name, data, maintype="application", subtype="octet-stream"):
    m.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)


def _mail(msg_id, subject="Hello", body="Hi", sender=CLIENT):
    m = EmailMessage()
    m["From"], m["Message-ID"], m["Subject"], m["Authentication-Results"] = sender, msg_id, subject, \
        f"mx.test.example; dmarc=pass header.from={sender.rpartition('@')[2]}"
    m.set_content(body)
    return m


def test_detect_unit():
    ctx = td.Context(people={"arjun mehta"})
    ts = (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes()
    assert td.looks_like_timesheet("Oct.xlsx", ts, ctx)[0]  # its own text says timesheet
    csv = b"Date,Hours\n2026-10-01,8\n2026-10-02,8\n2026-10-05,8\n2026-10-06,8\n2026-10-07,8\n"
    assert td.looks_like_timesheet("october.csv", csv, ctx)[0]  # hours by date
    assert td.looks_like_timesheet("x.csv", b"Arjun Mehta,Project,40\n", ctx)[0]  # a known consultant
    assert not td.looks_like_timesheet("x.csv", b"Item,Price\nTea,20\n", ctx)[0]
    assert not td.looks_like_timesheet("Invoice_INV-7.csv", b"Item,Price\nTea,20\n", td.Context(subject="timesheet"))[0]
    photo = b"\xff\xd8" + b"1" * 50000
    assert not td.looks_like_timesheet("IMG_1.jpg", photo, td.Context(sender="a@b.example"))[0]
    assert td.looks_like_timesheet("IMG_1.jpg", photo, td.Context(subject="My timesheet for Oct"))[0]
    assert td.looks_like_timesheet("IMG_1.jpg", photo, td.Context(sender="a@b.example", known_senders={"a@b.example"}))[0]
    assert td.looks_like_timesheet("IMG_1.jpg", photo, td.Context(sender="x@kforce.com", customer_domains={"kforce.com"}))[0]
    assert not td.looks_like_timesheet("payslip_oct.jpg", photo, td.Context(subject="timesheet"))[0]
    assert td.looks_like_timesheet("TS_Priya_Oct.jpg", photo, td.Context())[0]  # name says TS


def _inbox(api, boxes, address="inbox.box@gmail.com"):
    r = api.post("/email-intake/connect", json={"email": address, "password": "pw"})  # folder: INBOX by default
    assert r.status_code == 200 and r.json()["mailboxes"][0]["folder"] == "INBOX"
    return boxes["boxes"].setdefault(address, {})


def test_inbox_takes_only_timesheets_from_anyone(api, boxes):
    brightline(api)
    inbox = _inbox(api, boxes)
    assert api.get("/email-intake").json()["allowed_senders"] == []  # anyone
    m1 = _mail("<t1@x>", "October timesheet", sender="someone@anywhere.example")
    _att(m1, "Timesheet_Arjun_Mehta_Oct2026.xlsx", (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes())
    _att(m1, "menu.csv", b"Item,Price\nTea,20\n")  # not a timesheet: not sent to the AI
    inbox[1] = m1.as_bytes()
    inbox[2] = _mail("<n1@x>", "Lunch?", "see you").as_bytes()  # no attachments: not even logged
    m3 = _mail("<b1@x>", "Your statement")
    _att(m3, "statement_oct.pdf", (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes())
    inbox[3] = m3.as_bytes()
    fake_llm.CALLS.clear()
    r = check(api)
    assert r["new_files"] == 1
    assert fake_llm.CALLS == ["Timesheet_Arjun_Mehta_Oct2026.xlsx"]  # only the timesheet reached the AI
    by_id = {m["subject"]: m for m in r["recent"]}
    assert "Lunch?" not in by_id
    assert by_id["October timesheet"]["status"] == "taken"
    menu = by_id["October timesheet"]["files"][1]
    assert menu["result"] == "skipped" and menu["can_take"] is True
    st = by_id["Your statement"]
    assert st["status"] == "not_taken" and st["files"][0]["can_take"] is True


def test_take_this_file(api, boxes):
    inbox = _inbox(api, boxes)
    m = _mail("<x1@x>", "docs")
    _att(m, "october.pdf", (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes())
    inbox[1] = m.as_bytes()
    r = check(api)
    [entry] = r["recent"]
    assert entry["files"][0]["can_take"] is True and listed(api) == []
    r = api.post(f"/email-intake/messages/{entry['id']}/files/0/take")
    assert r.status_code == 200, r.text
    f = r.json()["recent"][0]["files"][0]
    assert f["result"] == "taken" and f["can_take"] is False
    assert api.post(f"/email-intake/messages/{entry['id']}/files/0/take").status_code == 400  # only once


def test_inbox_with_allowed_senders_leaves_others_untouched(api, boxes):
    inbox = _inbox(api, boxes)
    api.patch("/email-intake", json={"allowed_senders": ["@client.example"]})
    m = _mail("<o1@x>", "My timesheet", sender="stranger@other.example")
    _att(m, "Timesheet_Arjun_Mehta_Oct2026.xlsx", (OUT / "Timesheet_Arjun_Mehta_Oct2026.xlsx").read_bytes())
    inbox[1] = m.as_bytes()
    r = check(api)
    assert r["new_files"] == 0 and r["recent"] == []  # not logged
    assert boxes["fetched"] == []  # not even downloaded


def test_label_folder_still_takes_every_attachment(api, boxes):
    api.post("/email-intake/connect", json={"email": "lbl@gmail.com", "password": "pw", "folder": "Timesheets"})
    m = _mail("<l1@x>", "files")
    _att(m, "notes.csv", b"Item,Price\nTea,20\n")
    boxes["boxes"]["lbl@gmail.com"][1] = m.as_bytes()
    fake_llm.CALLS.clear()
    assert check(api)["new_files"] == 1 and fake_llm.CALLS == ["notes.csv"]  # labelled by you: the AI decides


def test_not_taken_entries_are_forgotten_after_15_days(api, boxes):
    from datetime import datetime, timedelta, timezone
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailMessage as EM
    inbox = _inbox(api, boxes)
    m = _mail("<old1@x>", "docs")
    _att(m, "menu.csv", b"Item,Price\nTea,20\n")
    inbox[1] = m.as_bytes()
    check(api)
    db = SessionLocal()
    row = db.query(EM).filter(EM.message_id == "<old1@x>").one()
    row.created_at = datetime.now(timezone.utc) - timedelta(days=16)
    db.commit()
    core.forget_old_not_taken(db)
    assert db.query(EM).filter(EM.message_id == "<old1@x>").count() == 0
    db.close()


def test_detect_contracts_and_work_order_timesheets():
    ctx = td.Context(people={"arjun mehta"})
    sow = (OUT / "Brightline_SOW_Arjun_Kavya.pdf").read_bytes()
    assert not td.looks_like_timesheet("statement_oct.pdf", sow, ctx)[0]  # mentions timesheets + a consultant, but a SOW
    wo = b"Work Order: WO-4500123\nConsultant,Date,Hours\n" + b"".join(
        f"Arjun Mehta,2026-10-0{d},8\n".encode() for d in range(1, 8))
    assert td.looks_like_timesheet("Arjun_Oct2026.csv", wo, ctx)[0]  # a Fieldglass-style sheet with a work order
