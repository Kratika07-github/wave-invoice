"""Payment reminders, emailed by themselves.

Switched on once (Invoices → Payment Reminders): pick the reminders (3 days before,
on the due date, 7 / 14 / 30 days after) and the connected mailbox. Every day,
after 9 am, each open invoice with money still due gets the reminder whose day has
come: from that mailbox, filled in from the invoice, PDF attached. Nobody has to
check a draft.

  * each reminder goes once per invoice (reminder_logs);
  * if two are due the same day (e.g. the app was off for a while) only the latest
    goes, the earlier one is marked skipped; a reminder more than 3 days late is
    not sent any more;
  * nothing dated before reminders were switched on is sent (no flood of old ones);
  * stops by itself once the invoice is paid, cancelled or archived; can be paused
    for one invoice;
  * a failed send (mailbox password changed, no internet, Render free blocking
    SMTP) is tried again the next day and shows in the bell.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import invoice_email as IE
from app.core.config import settings
from app.core.notify import notify
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceStatus
from app.models.notification import NotificationEvent as E
from app.models.reminder import ReminderLog, ReminderRule

log = logging.getLogger(__name__)

# the reminders a business can switch on, and which are on by default
STANDARD = (-3, 0, 7, 14, 30)
DEFAULT_ON = (0, 7)
CATCH_UP_DAYS = 3
OPEN = (InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE)

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def label_of(offset: int) -> str:
    if offset < 0:
        return f"{-offset} day{'s' if offset != -1 else ''} before the due date"
    if offset == 0:
        return "On the due date"
    return f"{offset} day{'s' if offset != 1 else ''} after the due date"


def rules(db: Session, business: Business, create: bool = False) -> dict[int, ReminderRule]:
    """{offset: rule} for the standard reminders (made when settings are first saved)."""
    found: dict[int, ReminderRule] = {}
    for r in db.query(ReminderRule).filter(ReminderRule.business_id == business.id).order_by(ReminderRule.created_at):
        found.setdefault(r.offset_days, r)
    if create:
        for off in STANDARD:
            if off not in found:
                r = ReminderRule(business_id=business.id, offset_days=off, label=label_of(off), enabled=off in DEFAULT_ON)
                db.add(r)
                found[off] = r
        db.flush()
    return found


def settings_view(db: Session, business: Business) -> dict:
    have = rules(db, business)
    senders = IE.senders(db, business)
    from_id = business.reminders_from if any(s["id"] == business.reminders_from for s in senders) else None
    if from_id is None and senders:
        ids = [s["id"] for s in senders]
        from_id = business.invoice_email_from if business.invoice_email_from in ids else ids[0]
    return {
        "enabled": business.reminders_enabled,
        "senders": senders,
        "from_id": from_id,
        "cc": business.reminders_cc or "",
        "rules": [{"offset_days": off, "label": label_of(off),
                   "enabled": have[off].enabled if off in have else off in DEFAULT_ON} for off in STANDARD],
        "started_on": business.reminders_started_on.isoformat() if business.reminders_started_on else None,
        "last_run": business.reminders_last_run.isoformat() if business.reminders_last_run else None,
        "send_hour": settings.reminders_hour,
    }


def save_settings(db: Session, business: Business, *, enabled: bool, from_id: str | None, cc: str,
                  on: dict[int, bool], today: date) -> dict:
    senders = [s["id"] for s in IE.senders(db, business)]
    if enabled and not senders:
        raise IE.EmailError("Connect a mailbox first: reminders are sent from it.")
    if enabled and from_id not in senders:
        raise IE.EmailError("Pick the mailbox reminders are sent from.")
    cc_list = IE.clean_addresses([cc], "CC")
    have = rules(db, business, create=True)
    for off, r in have.items():
        if off in on:
            r.enabled = bool(on[off])
    if enabled and not any(r.enabled for off, r in have.items() if off in STANDARD):
        raise IE.EmailError("Pick at least one reminder.")
    if enabled and not business.reminders_enabled:
        business.reminders_started_on = today  # from today on: nothing older is sent
        business.reminders_last_run = None
    business.reminders_enabled = enabled
    business.reminders_from = from_id if from_id in senders else business.reminders_from
    business.reminders_cc = ", ".join(cc_list) or None
    db.commit()
    return settings_view(db, business)


# ---------------------------------------------------------------- which reminder, when


def _sent_logs(db: Session, invoice_ids) -> set[tuple]:
    if not invoice_ids:
        return set()
    return {(lg.invoice_id, lg.reminder_rule_id)
            for lg in db.query(ReminderLog).filter(ReminderLog.invoice_id.in_(invoice_ids))}


def _amount_due(inv: Invoice) -> float:
    return max(float(inv.total) - float(inv.amount_paid or 0), 0.0)


def _open_invoices(db: Session, business: Business) -> list[Invoice]:
    rows = (db.query(Invoice).join(Customer, Customer.id == Invoice.customer_id)
            .filter(Invoice.business_id == business.id, Invoice.status.in_(OPEN),
                    Invoice.deleted_at.is_(None), Invoice.reminders_paused.is_(False),
                    Invoice.due_date.isnot(None), Customer.archived_at.is_(None)).all())  # archived customer: no reminders
    return [i for i in rows if _amount_due(i) > 0]


def plan(db: Session, business: Business, today: date) -> list[tuple[Invoice, ReminderRule, list[ReminderRule]]]:
    """[(invoice, the reminder to send today, earlier ones to mark skipped)]."""
    if not business.reminders_enabled:
        return []
    on = [r for off, r in rules(db, business).items() if r.enabled and off in STANDARD]
    if not on:
        return []
    invoices = _open_invoices(db, business)
    done = _sent_logs(db, [i.id for i in invoices])
    start = business.reminders_started_on or today
    out = []
    for inv in invoices:
        ready = []
        for r in on:
            day = inv.due_date + timedelta(days=r.offset_days)
            if day <= today and (inv.id, r.id) not in done and day >= start and (today - day).days <= CATCH_UP_DAYS:
                ready.append(r)
        if ready:
            ready.sort(key=lambda r: r.offset_days)
            out.append((inv, ready[-1], ready[:-1]))
    return out


def next_for(db: Session, business: Business, invoice: Invoice, today: date) -> dict:
    """For the invoice page: is it on, paused, what goes next and what went."""
    sent = (db.query(ReminderLog, ReminderRule).join(ReminderRule, ReminderRule.id == ReminderLog.reminder_rule_id)
            .filter(ReminderLog.invoice_id == invoice.id).order_by(ReminderLog.sent_at).all())
    history = [{"label": label_of(r.offset_days), "status": lg.status, "at": lg.sent_at.isoformat()} for lg, r in sent]
    nxt = None
    customer = db.get(Customer, invoice.customer_id)
    archived = customer is not None and customer.archived_at is not None
    if (business.reminders_enabled and not invoice.reminders_paused and not archived and invoice.status in OPEN
            and invoice.deleted_at is None and _amount_due(invoice) > 0 and invoice.due_date):
        done = {lg.reminder_rule_id for lg, _ in sent}
        start = business.reminders_started_on or today
        for off, r in sorted(rules(db, business).items()):
            if not r.enabled or off not in STANDARD or r.id in done:
                continue
            day = invoice.due_date + timedelta(days=off)
            if day >= start and (day >= today or (today - day).days <= CATCH_UP_DAYS):
                nxt = {"date": max(day, today).isoformat(), "label": label_of(off)}
                break
    return {"enabled": business.reminders_enabled, "paused": invoice.reminders_paused, "next": nxt, "history": history,
            # an open invoice that gets no reminders because its customer is archived
            "customer_archived": archived and invoice.status in OPEN and invoice.deleted_at is None and _amount_due(invoice) > 0}


# ---------------------------------------------------------------- the email


def compose(business: Business, invoice: Invoice, customer: Customer | None, rule: ReminderRule, today: date) -> tuple[str, str]:
    who = (customer.company or customer.name) if customer else "there"
    amount = IE._money(_amount_due(invoice), invoice.currency)
    due = IE._nice(invoice.due_date)
    no = invoice.invoice_number
    late = (today - invoice.due_date).days
    if late > 0:
        subject = f"Invoice {no} is {late} day{'s' if late != 1 else ''} overdue"
        first = f"Invoice {no} was due on {due} and is now {late} day{'s' if late != 1 else ''} overdue. {amount} is still due."
    elif late == 0:
        subject = f"Invoice {no} is due today"
        first = f"This is a friendly reminder that invoice {no} for {amount} is due today ({due})."
    else:
        subject = f"Reminder: Invoice {no} is due on {due}"
        first = f"This is a friendly reminder that invoice {no} for {amount} is due on {due}."
    lines = [f"Hi {who} team,", "", first, "", "The invoice is attached again for your reference."]
    if invoice.po_number:
        lines += [f"PO: {invoice.po_number}"]
    lines += ["", "If you've already paid, please ignore this email, and thank you!",
              "If you have any questions, just reply to this email.", "", "Thanks,", business.name]
    return subject, "\n".join(lines)


def run(db: Session, business: Business, today: date) -> dict:
    """Send today's reminders for one business. Safe to call any number of times a day."""
    lock_key = str(business.id)
    with _locks_guard:
        lock = _locks.setdefault(lock_key, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"sent": 0, "failed": 0, "skipped": 0, "running": True}
    try:
        return _run(db, business, today)
    finally:
        lock.release()


def _run(db: Session, business: Business, today: date) -> dict:
    counts = {"sent": 0, "failed": 0, "skipped": 0}
    todo = plan(db, business, today)
    senders = [s["id"] for s in IE.senders(db, business)]
    if todo and business.reminders_from not in senders:
        notify(db, business.id, E.INVOICE_EMAIL_FAILED,
               "Payment reminders couldn't go: the mailbox they're sent from isn't connected. Pick one in Payment Reminders.",
               link="/sales/invoices", key=f"rem_nobox:{today.isoformat()}")
        db.commit()
        return {**counts, "failed": len(todo)}
    cc = [c for c in (business.reminders_cc or "").split(",") if c.strip()]
    for inv, rule, earlier in todo:
        for r in earlier:
            db.add(ReminderLog(business_id=business.id, invoice_id=inv.id, reminder_rule_id=r.id, status="skipped"))
            counts["skipped"] += 1
        customer = db.get(Customer, inv.customer_id)
        to = IE.customer_email(db, business, inv)
        if not to:
            who = (customer.company or customer.name) if customer else "the customer"
            notify(db, business.id, E.INVOICE_EMAIL_FAILED,
                   f"Reminder for {inv.invoice_number} not sent: no email for {who}. "
                   "Add it to the customer.", invoice_id=inv.id, key=f"rem_noemail:{inv.id}:{rule.id}")
            db.commit()
            counts["failed"] += 1
            continue
        subject, message = compose(business, inv, customer, rule, today)
        try:
            IE.deliver(db, business, inv, sender_id=business.reminders_from, to=[to], cc=cc, subject=subject,
                       message=message, sent_by="payment reminders")
        except IE.EmailError as exc:
            notify(db, business.id, E.INVOICE_EMAIL_FAILED, f"Couldn't email the reminder for {inv.invoice_number}: {exc}",
                   invoice_id=inv.id, key=f"rem_fail:{inv.id}:{rule.id}:{today.isoformat()}")
            db.commit()  # the failed try is kept; tried again tomorrow
            counts["failed"] += 1
            continue
        db.add(ReminderLog(business_id=business.id, invoice_id=inv.id, reminder_rule_id=rule.id, status="sent"))
        notify(db, business.id, E.REMINDER_SENT,
               f"Reminder emailed for {inv.invoice_number} ({label_of(rule.offset_days).lower()}) to {to}",
               invoice_id=inv.id, key=f"rem_sent:{inv.id}:{rule.id}")
        db.commit()
        counts["sent"] += 1
    business.reminders_last_run = today
    db.commit()
    return counts


def run_all_due(db: Session, today: date) -> dict:
    """Every business with reminders on that hasn't had today's run (the background loop / cron)."""
    q = db.query(Business).filter(Business.reminders_enabled.is_(True),
                                  (Business.reminders_last_run.is_(None)) | (Business.reminders_last_run != today))
    total = {"businesses": 0, "sent": 0, "failed": 0}
    for b in q.all():
        try:
            c = run(db, b, today)
        except Exception:  # noqa: BLE001 — one business must not stop the others
            log.exception("payment reminders failed for %s", b.id)
            db.rollback()
            continue
        total["businesses"] += 1
        total["sent"] += c.get("sent", 0)
        total["failed"] += c.get("failed", 0)
    return total


# ---------------------------------------------------------------- the daily loop

_stop = threading.Event()
_thread: threading.Thread | None = None


def local_now() -> datetime:
    return datetime.now(ZoneInfo(settings.reminders_timezone))


def _loop() -> None:
    from app.core.activity import background_session

    while not _stop.is_set():
        now = local_now()
        if now.hour >= settings.reminders_hour:
            db = background_session("system")
            try:
                run_all_due(db, now.date())
            except Exception:  # noqa: BLE001
                log.exception("payment reminders loop")
            finally:
                db.close()
        _stop.wait(600)  # look again in 10 minutes (each business runs once a day)


def start() -> None:
    global _thread
    if not settings.email_poller or (_thread is not None and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="payment-reminders", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
