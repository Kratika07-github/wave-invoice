"""Daily notification checks: invoices due in 3 days, overdue invoices, contracts
(PO / SOW / MSA, assignments) ending in 30 days, and timesheets still missing
after the 5th. Each thing is told once (notification keys), so running it again
the same day, or every day, never repeats a notification.

It runs by itself the first time someone opens the app on a new day, and can
also be called by an outside cron (POST /api/cron/daily-checks).
Nothing here changes an invoice: an overdue invoice keeps its status.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.notify import BILL_PAGE, notify
from app.models.business import Business
from app.models.invoice import Invoice
from app.models.notification import NotificationEvent as E

log = logging.getLogger(__name__)

DUE_SOON_DAYS = 3
CONTRACT_DAYS = 30
MISSING_AFTER_DAY = 5  # timesheets for last month are chased from the 5th


def run_if_due(db: Session, business: Business, today: date) -> int:
    """Run today's checks once (first call of the day). Returns how many notifications were added."""
    if business.notifications_checked_on == today:
        return 0
    return run(db, business, today)


def run(db: Session, business: Business, today: date) -> int:
    from app.assistant import data as D  # the same numbers the chat gives

    added = 0
    try:
        names = D.customer_names(db, business.id)
        rows = (db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status.in_(D.OPEN),
                                         Invoice.due_date.isnot(None)).all())
        for inv in rows:
            due = D._due(inv)
            if due <= 0:
                continue
            who = names.get(inv.customer_id, "—")
            if inv.due_date < today:
                added += bool(notify(db, business.id, E.INVOICE_OVERDUE,
                                     f"{inv.invoice_number} is overdue: {D.money(due, inv.currency)} from {who}, "
                                     f"due {D.nice_date(inv.due_date)}", invoice_id=inv.id, key=f"overdue:{inv.id}"))
            elif inv.due_date <= today + timedelta(days=DUE_SOON_DAYS):
                when = "today" if inv.due_date == today else f"on {D.nice_date(inv.due_date)}"
                added += bool(notify(db, business.id, E.INVOICE_DUE_SOON,
                                     f"{inv.invoice_number} is due {when}: {D.money(due, inv.currency)} from {who}",
                                     invoice_id=inv.id, key=f"due_soon:{inv.id}:{inv.due_date.isoformat()}"))

        for c in D.contract_expiry(db, business, today, CONTRACT_DAYS)["soon"]:
            days = c["days"]
            left = "today" if days == 0 else ("tomorrow" if days == 1 else f"in {days} days")
            added += bool(notify(db, business.id, E.CONTRACT_EXPIRING,
                                 f"{c['what']} for {c['customer']} ends {left} ({c['date']})", link="/sales/documents",
                                 key=f"contract:{c['customer']}:{c['what']}:{c['date']}"))

        if today.day >= MISSING_AFTER_DAY:
            prev = (today.year - (today.month == 1), 12 if today.month == 1 else today.month - 1)
            miss = D.timesheets_missing(db, business, today, prev)
            if miss["count"]:
                people = ", ".join(r["person"] for r in miss["rows"][:5]) + (" …" if miss["count"] > 5 else "")
                n = miss["count"]
                added += bool(notify(db, business.id, E.TIMESHEETS_MISSING,
                                     f"{n} timesheet{'s' if n != 1 else ''} for {miss['month']} not in yet: {people}",
                                     link=BILL_PAGE, key=f"missing:{prev[0]}-{prev[1]:02d}"))
        business.notifications_checked_on = today
        db.commit()
    except Exception:  # noqa: BLE001 — the bell must open even if a check fails
        log.exception("daily notification checks failed for %s", business.id)
        db.rollback()
    return added


def run_all(db: Session, today: date) -> dict:
    """Every business not checked yet today (the outside cron)."""
    done, added = 0, 0
    q = db.query(Business).filter((Business.notifications_checked_on.is_(None)) | (Business.notifications_checked_on != today))
    for b in q.all():
        added += run(db, b, today)
        done += 1
    return {"businesses": done, "added": added}
