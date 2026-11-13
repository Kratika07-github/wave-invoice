"""Chat assistant Phase 3: actions from chat. Every action is a preview first;
only Confirm (button or a typed "haan") runs it, once, through the app's own
code; Cancel / a stale preview / another business change nothing."""
from datetime import date, timedelta

from test_assistant import ask, world


def confirm_button(reply):
    return next(b for b in reply["buttons"] if b.get("ask", {}).get("intent") == "action_confirm")


def cancel_button(reply):
    return next(b for b in reply["buttons"] if b.get("ask", {}).get("intent") == "action_cancel")


def all_on(monkeypatch):
    from app.assistant import actions
    monkeypatch.setattr(actions, "OFF", set())


def to_approve(api):
    return [i for i in api.get("/invoices").json() if i["status"] == "draft"
            and ((i.get("fill_source") or {}).get("ai") or {}).get("awaiting_approval")]


def actions_log(biz):
    from app.db.session import SessionLocal
    from app.models.assistant_action import AssistantAction
    db = SessionLocal()
    try:
        return [(a.action, a.status, a.done_by, a.summary) for a in
                db.query(AssistantAction).filter(AssistantAction.business_id == biz).order_by(AssistantAction.created_at).all()]
    finally:
        db.close()


def test_questions_are_not_actions(api):
    world(api)
    r = ask(api, "cancelled invoices")
    assert r["intent"] != "action_request"
    before = api.get("/invoices").json()
    for q, want in [("approve wali invoices", "approval_pending"), ("invoices waiting for approval", "approval_pending"),
                    ("rejected invoices", None), ("payments received this month", "payments_received"),
                    ("how do I approve an invoice", "help"), ("email se kya aaya", "email_intake"),
                    ("kitni invoices restored hai", "invoice_list")]:
        r = ask(api, q)
        assert not (r["intent"] or "").startswith("action_"), (q, r["intent"])
        if want:
            assert r["intent"] == want, (q, r["intent"])
    assert api.get("/invoices").json() == before


def test_approve_one_preview_then_confirm(api):
    world(api)
    waiting = to_approve(api)
    inv = waiting[0]
    r = ask(api, f"{inv['invoice_number']} approve kar do")
    assert r["intent"] == "action_approve" and r["level"] == 1
    rep = r["reply"]
    assert inv["invoice_number"] in rep["text"] and "Sent" in rep["text"]
    assert rep["items"][0]["title"] == inv["invoice_number"]
    assert confirm_button(rep)["style"] == "primary" and cancel_button(rep)
    assert r["state"]["pending_action"]
    # nothing changed by the preview
    assert len(to_approve(api)) == len(waiting)
    r2 = ask(api, button=confirm_button(rep)["ask"], state=r["state"])
    assert r2["intent"] == "action_confirm" and r2["reply"]["text"].startswith("Done") and r2["reply"]["changed"]
    after = api.get(f"/invoices/{inv['id']}").json()
    assert after["status"] == "sent" and after["fill_source"]["ai"]["approved_by"]
    assert len(to_approve(api)) == len(waiting) - 1
    # a second click does nothing more
    r3 = ask(api, button=confirm_button(rep)["ask"])
    assert "already" in r3["reply"]["text"]
    log = actions_log(api.biz)
    assert log[-1][0] == "approve" and log[-1][1] == "done" and log[-1][2].endswith("@test.example")


def test_typed_yes_confirms_and_no_cancels(api):
    world(api)
    inv = to_approve(api)[0]
    r = ask(api, f"approve {inv['invoice_number']}")
    r2 = ask(api, "nahi", state=r["state"])
    assert r2["intent"] == "action_cancel" and "Nothing was changed" in r2["reply"]["text"]
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "draft"
    r = ask(api, f"approve {inv['invoice_number']}")
    r2 = ask(api, "haan", state=r["state"])
    assert r2["intent"] == "action_confirm" and api.get(f"/invoices/{inv['id']}").json()["status"] == "sent"
    # "haan" with nothing waiting is just a message
    r3 = ask(api, "haan", state=r2["state"])
    assert r3["intent"] != "action_confirm"


def test_preview_lists_each_consultant_once(api):
    world(api)
    for inv in to_approve(api):
        r = ask(api, f"approve {inv['invoice_number']}")
        names = r["reply"]["items"][0]["subtitle"].split(" · ", 1)[1].split(", ")
        assert len(names) == len(set(names)) and not any("overtime" in n.lower() for n in names), names


def test_approve_without_number_asks_which(api):
    world(api)
    n = len(to_approve(api))
    r = ask(api, "approve kar do")
    assert r["intent"] == "action_approve" and r["level"] == 3 and "Which invoice" in r["reply"]["text"]
    picks = [b for b in r["reply"]["buttons"] if b["ask"]["intent"] == "action_approve" and b["ask"]["slots"].get("invoice")]
    assert len(picks) == n
    r2 = ask(api, button=picks[0]["ask"])
    assert r2["intent"] == "action_approve" and confirm_button(r2["reply"])
    assert len(to_approve(api)) == n  # still only a preview


def test_approve_all_ready(api):
    world(api)
    waiting = to_approve(api)
    ready = [i for i in waiting if not i.get("review_fields")]
    r = ask(api, "saari ready invoices approve karo")
    assert r["intent"] == "action_approve"
    if not ready:
        assert "Review it once" in r["reply"]["text"]
        return
    b = confirm_button(r["reply"])
    ask(api, button=b["ask"])
    assert len(to_approve(api)) == len(waiting) - len(ready)


def test_approve_refused_when_not_waiting(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"approve {no}")
    assert r["intent"] == "action_approve" and "isn't waiting for approval" in r["reply"]["text"]
    assert not any(b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"])


def test_approved_in_the_app_meanwhile(api):
    world(api)
    inv = to_approve(api)[0]
    r = ask(api, f"approve {inv['invoice_number']}")
    assert api.post("/ai-billing/approve", json={"invoice_ids": [inv["id"]]}).status_code == 200
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert "couldn't" in r2["reply"]["text"] and "Nothing was changed" in r2["reply"]["text"]
    assert actions_log(api.biz)[-1][1] == "failed"


def test_reject_then_undo_restore(api):
    world(api)
    inv = to_approve(api)[0]
    no = inv["invoice_number"]
    r = ask(api, f"{no} reject karo")
    assert r["intent"] == "action_reject" and "Archive" in r["reply"]["text"]
    assert confirm_button(r["reply"])["style"] == "danger"
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert "rejected" in r2["reply"]["text"]
    assert api.get(f"/invoices/{inv['id']}").status_code == 404  # in the Archive now
    undo = next(b for b in r2["reply"]["buttons"] if b["ask"]["intent"] == "action_restore")
    r3 = ask(api, button=undo["ask"])
    assert r3["intent"] == "action_restore" and "Restored" in r3["reply"]["text"]
    ask(api, button=confirm_button(r3["reply"])["ask"])
    assert api.get(f"/invoices/{inv['id']}").json()["restored_at"]


def test_restore_typed_and_not_in_archive(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"restore {no}")
    assert r["intent"] == "action_restore" and "isn't in the Archive" in r["reply"]["text"]
    extra = api.invoice(w["plain"], lines=[{"name": "Setup", "quantity": "1", "unit_price": "700"}])
    assert api.delete(f"/invoices/{extra['id']}").status_code == 204
    r = ask(api, f"{extra['invoice_number']} ko archive se wapas lao")
    assert r["intent"] == "action_restore"
    r2 = ask(api, "yes", state=r["state"])
    assert r2["reply"]["text"].startswith("Done")
    assert api.get(f"/invoices/{extra['id']}").status_code == 200


def test_record_payment(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    w = world(api)
    inv = w["plain_invoice"]
    no = inv["invoice_number"]
    r = ask(api, f"{no} ka 1500 payment aa gaya upi se")
    assert r["intent"] == "action_payment"
    t = r["reply"]["text"]
    assert "1,500.00" in t and "UPI" in t and "Partially paid" in t and "4,000.00" in t
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert "Partially paid" in r2["reply"]["text"] and "2,500.00" in r2["reply"]["text"]
    pays = api.get(f"/invoices/{inv['id']}/payments").json()
    assert sorted(p["amount"] for p in pays) == ["1000.00", "1500.00"] and any(p["method"] == "upi" and p["notes"] == "Recorded from chat" for p in pays)
    # no amount: the full amount due, marked paid
    r = ask(api, f"record payment for {no}")
    assert "2,500.00" in r["reply"]["text"] and "Bank transfer" in r["reply"]["text"]
    r2 = ask(api, "confirm", state=r["state"])
    assert "fully **Paid**" in r2["reply"]["text"]
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "paid"
    r = ask(api, f"mark {no} as paid")
    assert r["intent"] == "action_payment" and "already fully paid" in r["reply"]["text"]


def test_payment_checks(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"{no} ka 90000 payment aa gaya")
    assert r["intent"] == "action_payment" and "more than what's due" in r["reply"]["text"]
    assert not any(b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"])
    draft = to_approve(api)[0]["invoice_number"]
    r = ask(api, f"record payment on {draft}")
    assert "still a draft" in r["reply"]["text"]
    r = ask(api, "record a payment")  # only one unpaid invoice: straight to its preview
    assert r["intent"] == "action_payment" and no in r["reply"]["text"] and confirm_button(r["reply"])
    y = (date.today() - timedelta(days=1))
    r = ask(api, f"{no} ka 500 payment {y.day} {y.strftime('%b').lower()} ko aaya")
    assert r["intent"] == "action_payment" and "500.00" in r["reply"]["text"]


def test_other_business_cannot_confirm(client, api):
    from conftest import Api
    world(api)
    inv = to_approve(api)[0]
    r = ask(api, f"approve {inv['invoice_number']}")
    other = Api(client)
    b = confirm_button(r["reply"])
    r2 = other.post("/assistant/ask", json={"ask": b["ask"], "state": {}}).json()
    assert "couldn't find" in r2["reply"]["text"]
    assert api.get(f"/invoices/{inv['id']}").json()["status"] == "draft"


def test_expired_preview(api):
    world(api)
    inv = to_approve(api)[0]
    r = ask(api, f"approve {inv['invoice_number']}")
    from app.db.session import SessionLocal
    from app.models.assistant_action import AssistantAction
    from datetime import datetime, timezone
    db = SessionLocal()
    row = db.query(AssistantAction).filter(AssistantAction.business_id == api.biz).first()
    row.created_at = datetime.now(timezone.utc) - timedelta(minutes=20)
    db.commit(); db.close()
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert "15 minutes" in r2["reply"]["text"] and api.get(f"/invoices/{inv['id']}").json()["status"] == "draft"


def test_check_mail_now(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    world(api)
    r = ask(api, "check mail now")
    assert r["intent"] == "action_check_mail"
    assert "mail" in r["reply"]["text"].lower()
    assert actions_log(api.biz)[-1][0] == "check_mail"


def test_other_actions_still_not_from_chat(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    r = ask(api, f"{no} bhej do")  # the "Send an invoice" guide: the app doesn't email invoices
    assert r["intent"] == "help" and r["state"]["help_topic"] == "send-invoice" and r["reply"]["text"].startswith("I can't do that from chat")
    r = ask(api, f"change the status of {no} to draft")
    assert r["intent"] == "action_request" and "approve or reject" in r["reply"]["text"]
    r = ask(api, f"delete {no} permanently")  # never from chat
    assert "only be done in the app" in r["reply"]["text"] and not any(
        b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"])
    r = ask(api, "send reminder to plain co")  # the app doesn't email reminders yet: said plainly
    assert r["intent"] == "action_request" and "Payment reminders are **off**" in r["reply"]["text"]


def test_mark_draft_as_sent(api):
    w = world(api)
    d = api.invoice(w["plain"], lines=[{"name": "Setup", "quantity": "1", "unit_price": "700"}])
    r = ask(api, f"mark {d['invoice_number']} as sent")
    assert r["intent"] == "action_mark_sent" and "doesn't email" in r["reply"]["text"]
    assert api.get(f"/invoices/{d['id']}").json()["status"] == "draft"
    r2 = ask(api, "haan", state=r["state"])
    assert "now **Sent**" in r2["reply"]["text"] and api.get(f"/invoices/{d['id']}").json()["status"] == "sent"
    # an AI invoice is approved instead; a sent one isn't a draft
    ai = to_approve(api)[0]["invoice_number"]
    r = ask(api, f"mark {ai} as sent")
    assert "approved instead" in r["reply"]["text"] and r["reply"]["buttons"][0]["ask"]["intent"] == "action_approve"
    r = ask(api, f"mark {d['invoice_number']} as sent")
    assert "isn't a draft" in r["reply"]["text"]


def test_cancel_or_void_from_chat_shows_how(api):
    w = world(api)
    no = w["plain_invoice"]["invoice_number"]
    # voiding needs a reason: chat explains how to do it in the app, nothing changes
    for q in (f"mark {no} as cancelled", f"{no} cancel kar do", f"void {no}", "mark the status of invoice that is sent as cancelled"):
        r = ask(api, q)
        t = r["reply"]["text"]
        assert "Void Invoice" in t and "reason" in t, (q, t)
        assert not any(b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"]), q
    assert api.get(f"/invoices/{w['plain_invoice']['id']}").json()["status"] != "void"


def test_move_to_archive_and_undo(api):
    w = world(api)
    d = api.invoice(w["plain"], lines=[{"name": "Setup", "quantity": "1", "unit_price": "700"}])
    r = ask(api, f"delete {d['invoice_number']}")
    assert r["intent"] == "action_archive" and "restored" in r["reply"]["text"]
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert "moved to the **Archive**" in r2["reply"]["text"] and api.get(f"/invoices/{d['id']}").status_code == 404
    undo = next(b for b in r2["reply"]["buttons"] if b["ask"]["intent"] == "action_restore")
    r3 = ask(api, button=undo["ask"])
    ask(api, button=confirm_button(r3["reply"])["ask"])
    assert api.get(f"/invoices/{d['id']}").status_code == 200
    # a sent invoice isn't deleted: it's voided in the app (same rule as the app)
    r = ask(api, f"{w['plain_invoice']['invoice_number']} archive kar do")
    assert "voided" in r["reply"]["text"] and "Void Invoice" in r["reply"]["text"]
    assert not any(b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"])


def test_take_file_from_email(api, monkeypatch):
    all_on(monkeypatch)  # switched off in chat for now; the code is still tested
    import uuid as _uuid
    from app.core import email_intake as intake_core
    from app.db.session import SessionLocal
    from app.models.email_intake import EmailMessage
    world(api)
    db = SessionLocal()
    for who, fname in (("priya@softcom.example", "Priya_Nair_hours.pdf"), ("ops@pcb.example", "PCB_notes.pdf")):
        db.add(EmailMessage(business_id=_uuid.UUID(api.biz), message_id=f"<{fname}>", sender=who, subject="October",
                            status="not_taken", files=[{"filename": fname, "result": "skipped", "take": True, "part": 0,
                                                        "reason": "Looks like a document, not a timesheet.", "sha256": fname}]))
    db.commit(); db.close()
    taken = []

    def fake_take(db, business_id, entry, index):
        files = [dict(f) for f in entry.files]
        files[index]["result"] = "taken"
        entry.files = files
        db.commit()
        taken.append(files[index]["filename"])
        return _uuid.uuid4()
    monkeypatch.setattr(intake_core, "take_file", fake_take)
    monkeypatch.setattr(intake_core, "process_documents", lambda ids: None)
    r = ask(api, "take the file from email")
    assert r["intent"] == "action_take_file" and "Which file" in r["reply"]["text"] and len(r["reply"]["buttons"]) == 2
    r = ask(api, "priya ka email wala timesheet le lo")
    assert r["intent"] == "action_take_file" and "Priya_Nair_hours.pdf" in r["reply"]["text"] and "Looks like a document" in r["reply"]["text"]
    r2 = ask(api, button=confirm_button(r["reply"])["ask"])
    assert r2["reply"]["text"].startswith("Done") and taken == ["Priya_Nair_hours.pdf"]
    r = ask(api, "take that file from email")  # only one left: straight to it
    assert "PCB_notes.pdf" in r["reply"]["text"] and confirm_button(r["reply"])


def test_only_one_possible_goes_straight_to_preview(api):
    world(api)
    inv = to_approve(api)[0]
    ask(api, button=confirm_button(ask(api, f"reject {inv['invoice_number']}")["reply"])["ask"])
    r = ask(api, "which invoices are there in archived")
    assert r["intent"] == "archived_invoices"
    r = ask(api, "restore that invoice", state=r["state"])  # only one is in the Archive
    assert r["intent"] == "action_restore" and inv["invoice_number"] in r["reply"]["text"] and confirm_button(r["reply"])
    r2 = ask(api, "yes", state=r["state"])
    assert r2["reply"]["text"].startswith("Done")


def test_that_invoice_uses_the_one_just_talked_about(api):
    world(api)
    inv = to_approve(api)[0]
    r = ask(api, f"{inv['invoice_number']} ka status")
    r = ask(api, "isko approve kar do", state=r["state"])
    assert r["intent"] == "action_approve" and inv["invoice_number"] in r["reply"]["text"] and confirm_button(r["reply"])


def test_yes_to_which_invoice_question(api):
    world(api)
    r = ask(api, "approve kar do")  # three are waiting: asks which
    assert "Which invoice" in r["reply"]["text"]
    r2 = ask(api, "yes", state=r["state"])
    assert "Pick it from the options" in r2["reply"]["text"]
    r3 = ask(api, "nahi", state=r["state"])
    assert "won't do anything" in r3["reply"]["text"]


def test_delete_by_customer_name(api):
    w = world(api)
    r = ask(api, "delete invoice of softcom systems")  # Softcom's only invoice is an AI one waiting
    assert r["intent"] == "action_archive" and "reject it instead" in r["reply"]["text"]
    assert r["reply"]["buttons"][0]["ask"]["intent"] == "action_reject"
    d = api.invoice(w["plain"], lines=[{"name": "Setup", "quantity": "1", "unit_price": "700"}])
    r = ask(api, "plain co ka bill delete karo")  # the paid one can't go: only the new draft fits
    assert r["intent"] == "action_archive" and d["invoice_number"] in r["reply"]["text"] and confirm_button(r["reply"])
    r = ask(api, "yes delete it")
    assert r["intent"] == "action_archive"
    r = ask(api, "cancel the plain co invoice")
    assert "Void Invoice" in r["reply"]["text"]
    # "cancel it" while a preview waits = don't do it
    r = ask(api, f"approve {to_approve(api)[0]['invoice_number']}")
    r2 = ask(api, "cancel it", state=r["state"])
    assert r2["intent"] == "action_cancel" and "Nothing was changed" in r2["reply"]["text"]


def test_void_invoices_in_chat(api):
    w = world(api)
    c = api.customer("Void Test Co")
    s = api.invoice(c)
    api.post(f"/invoices/{s['id']}/status", json={"status": "sent"})
    assert api.post(f"/invoices/{s['id']}/void", json={"reason": "duplicate"}).status_code == 200
    r = ask(api, "void invoices dikhao")
    assert r["intent"] == "invoice_list" and s["invoice_number"] in str(r["reply"]), r["reply"]["text"]
    r = ask(api, "cancelled invoices")
    assert s["invoice_number"] in str(r["reply"])
    # a void invoice can't take a payment, can't be deleted from chat
    r = ask(api, f"{s['invoice_number']} ka payment aa gaya")
    assert not any(b.get("ask", {}).get("intent") == "action_confirm" for b in r["reply"]["buttons"])
    r = ask(api, f"delete {w['plain_invoice']['invoice_number']}")  # sent: voided in the app, not deleted
    assert "Void Invoice" in r["reply"]["text"]
