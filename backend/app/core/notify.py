"""Notifications for the bell in the top bar.

notify() is called where things happen (AI billing made an invoice, a timesheet
came in, an invoice was approved…). It never breaks the work it reports on: any
problem is logged and skipped. A `key` makes it once-only ("due_soon:<id>"), so
the daily checks and AI billing re-runs never repeat themselves.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationEvent

log = logging.getLogger(__name__)

BILL_PAGE = "/sales/bill-from-timesheets"


def notify(db: Session, business_id: uuid.UUID, event: NotificationEvent, message: str, *,
           invoice_id: uuid.UUID | str | None = None, link: str | None = None, key: str | None = None,
           commit: bool = False) -> Notification | None:
    """Add a notification to `db` (saved with the caller's commit, or now if commit=True).
    Returns None when one with the same key already exists."""
    try:
        if key and db.query(Notification.id).filter(Notification.business_id == business_id,
                                                    Notification.key == key[:200]).first():
            return None
        n = Notification(business_id=business_id, event=event, message=message[:500],
                         invoice_id=uuid.UUID(str(invoice_id)) if invoice_id else None,
                         link=link[:300] if link else None, key=key[:200] if key else None)
        if commit:
            with db.begin_nested():  # a duplicate key (two runs at once) only drops this one
                db.add(n)
            db.commit()
        else:
            db.add(n)
        return n
    except Exception:  # noqa: BLE001 — a notification must never break the real work
        log.exception("notification %s skipped", event)
        return None


def money(amount, currency: str | None) -> str:
    try:
        return f"{currency or ''} {float(amount):,.2f}".strip()
    except (TypeError, ValueError):
        return str(amount)
