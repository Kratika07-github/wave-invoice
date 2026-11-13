import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceStatus
from app.models.notification import Notification, NotificationEvent
from app.models.payment import Payment, PaymentMethod


def get_amount_paid(db: Session, invoice_id: uuid.UUID) -> Decimal:
    total = db.query(func.coalesce(func.sum(Payment.amount), 0)).filter(
        Payment.invoice_id == invoice_id
    ).scalar()
    return Decimal(total)


def _recompute_invoice_status(invoice: Invoice, amount_paid: Decimal) -> None:
    """Derives invoice.status from amount_paid vs invoice.total. Only ever
    touches PAID/PARTIALLY_PAID/SENT — never overrides DRAFT or CANCELLED,
    and never auto-downgrades OVERDUE (that's mark_overdue_invoices' job,
    not this function's)."""
    invoice.amount_paid = amount_paid
    if invoice.status in (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED, InvoiceStatus.VOID):
        return

    if amount_paid >= invoice.total and invoice.total > 0:
        invoice.status = InvoiceStatus.PAID
    elif amount_paid > 0:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    elif invoice.status in (InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID):
        # A payment was deleted back down to zero — fall back to SENT.
        invoice.status = InvoiceStatus.SENT


def record_payment(
    db: Session,
    invoice: Invoice,
    amount: Decimal,
    payment_date: date,
    method: PaymentMethod,
    reference: str | None,
    notes: str | None,
) -> Payment:
    if invoice.status in (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED, InvoiceStatus.VOID):
        raise ValueError(f"Cannot record a payment against a {invoice.status.value} invoice")
    if amount <= 0:
        raise ValueError("Payment amount must be positive")

    existing_paid = get_amount_paid(db, invoice.id)
    if existing_paid + amount > invoice.total:
        raise ValueError(
            f"Payment of {amount} would exceed the invoice total "
            f"(already paid {existing_paid} of {invoice.total})"
        )

    payment = Payment(
        business_id=invoice.business_id,
        invoice_id=invoice.id,
        amount=amount,
        payment_date=payment_date,
        method=method,
        reference=reference,
        notes=notes,
    )
    db.add(payment)
    db.flush()

    _recompute_invoice_status(invoice, existing_paid + amount)

    event = (
        NotificationEvent.INVOICE_PAID
        if invoice.status == InvoiceStatus.PAID
        else NotificationEvent.INVOICE_PARTIALLY_PAID
    )
    db.add(
        Notification(
            business_id=invoice.business_id,
            invoice_id=invoice.id,
            event=event,
            message=f"{invoice.invoice_number}: payment of {amount} recorded ({invoice.status.value})",
        )
    )
    return payment


def delete_payment(db: Session, invoice: Invoice, payment: Payment) -> None:
    """Voids a payment and recalculates the invoice's status/amount_paid."""
    db.delete(payment)
    db.flush()  # emits the DELETE so the sum below excludes it
    remaining = get_amount_paid(db, invoice.id)
    _recompute_invoice_status(invoice, remaining)

def refresh_invoice_status(invoice: Invoice) -> None:
    """Re-derive paid / partially-paid after an invoice's total changed
    (e.g. it was edited). Uses the amount already recorded on the invoice."""
    _recompute_invoice_status(invoice, invoice.amount_paid)
