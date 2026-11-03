import uuid
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceStatus
from app.models.notification import Notification, NotificationEvent
from app.models.reminder import ReminderLog, ReminderRule

_REMINDER_ELIGIBLE_STATUSES = (
    InvoiceStatus.SENT,
    InvoiceStatus.VIEWED,
    InvoiceStatus.OVERDUE,
    InvoiceStatus.PARTIALLY_PAID,
)


def mark_overdue_invoices(db: Session, business_id: uuid.UUID) -> list[Invoice]:
    """Flips any SENT/VIEWED/PARTIALLY_PAID invoice past its due_date to
    OVERDUE. Does not commit — caller decides when."""
    today = date.today()
    candidates = (
        db.query(Invoice)
        .filter(
            Invoice.business_id == business_id,
            Invoice.status.in_((InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID)),
            Invoice.due_date < today,
        )
        .all()
    )
    for inv in candidates:
        inv.status = InvoiceStatus.OVERDUE
        db.add(
            Notification(
                business_id=business_id,
                invoice_id=inv.id,
                event=NotificationEvent.INVOICE_OVERDUE,
                message=f"{inv.invoice_number} is now overdue (due {inv.due_date.isoformat()})",
            )
        )
    return candidates


def get_due_reminders(db: Session, business_id: uuid.UUID) -> list[tuple[Invoice, ReminderRule]]:
    today = date.today()
    rules = (
        db.query(ReminderRule)
        .filter(ReminderRule.business_id == business_id, ReminderRule.enabled.is_(True))
        .all()
    )
    if not rules:
        return []

    invoices = (
        db.query(Invoice)
        .filter(Invoice.business_id == business_id, Invoice.status.in_(_REMINDER_ELIGIBLE_STATUSES))
        .all()
    )

    already_sent = {
        (log.invoice_id, log.reminder_rule_id)
        for log in db.query(ReminderLog).filter(ReminderLog.business_id == business_id).all()
    }

    due = []
    for inv in invoices:
        for rule in rules:
            target = inv.due_date + timedelta(days=rule.offset_days)
            if target <= today and (inv.id, rule.id) not in already_sent:
                due.append((inv, rule))
    return due


def send_due_reminders(db: Session, business_id: uuid.UUID) -> list[ReminderLog]:
    """Stub 'send': logs a ReminderLog + Notification instead of actually
    emailing/WhatsApp-ing — real delivery is a later phase. Commits."""
    sent: list[ReminderLog] = []
    for invoice, rule in get_due_reminders(db, business_id):
        log = ReminderLog(business_id=business_id, invoice_id=invoice.id, reminder_rule_id=rule.id)
        db.add(log)
        db.add(
            Notification(
                business_id=business_id,
                invoice_id=invoice.id,
                event=NotificationEvent.REMINDER_SENT,
                message=f"Reminder sent for {invoice.invoice_number} (rule offset {rule.offset_days:+d}d)",
            )
        )
        sent.append(log)

    db.commit()
    for log in sent:
        db.refresh(log)
    return sent