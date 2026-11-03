import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.bill import Bill, BillStatus
from app.models.bill_payment import BillPayment
from app.models.notification import Notification, NotificationEvent
from app.models.payment import PaymentMethod

# Exact mirror of app/core/payment_calc.py, applied to Bill/BillPayment
# instead of Invoice/Payment. Kept as a parallel file rather than a shared
# generic one so invoice-side and bill-side payment logic can diverge later
# (e.g. bill payments will eventually need a "paid from which bank account"
# field that invoice payments never will) without one change silently
# affecting the other.


def get_amount_paid(db: Session, bill_id: uuid.UUID) -> Decimal:
    total = db.query(func.coalesce(func.sum(BillPayment.amount), 0)).filter(
        BillPayment.bill_id == bill_id
    ).scalar()
    return Decimal(total)


def _recompute_bill_status(bill: Bill, amount_paid: Decimal) -> None:
    bill.amount_paid = amount_paid
    if bill.status in (BillStatus.DRAFT, BillStatus.CANCELLED):
        return

    if amount_paid >= bill.total and bill.total > 0:
        bill.status = BillStatus.PAID
    elif amount_paid > 0:
        bill.status = BillStatus.PARTIALLY_PAID
    elif bill.status in (BillStatus.PAID, BillStatus.PARTIALLY_PAID):
        bill.status = BillStatus.UNPAID


def record_bill_payment(
    db: Session,
    bill: Bill,
    amount: Decimal,
    payment_date: date,
    method: PaymentMethod,
    reference: str | None,
    notes: str | None,
) -> BillPayment:
    if bill.status in (BillStatus.DRAFT, BillStatus.CANCELLED):
        raise ValueError(f"Cannot record a payment against a {bill.status.value} bill")
    if amount <= 0:
        raise ValueError("Payment amount must be positive")

    existing_paid = get_amount_paid(db, bill.id)
    if existing_paid + amount > bill.total:
        raise ValueError(
            f"Payment of {amount} would exceed the bill total "
            f"(already paid {existing_paid} of {bill.total})"
        )

    payment = BillPayment(
        business_id=bill.business_id,
        bill_id=bill.id,
        amount=amount,
        payment_date=payment_date,
        method=method,
        reference=reference,
        notes=notes,
    )
    db.add(payment)
    db.flush()

    _recompute_bill_status(bill, existing_paid + amount)

    event = NotificationEvent.INVOICE_PAID if bill.status == BillStatus.PAID else NotificationEvent.INVOICE_PARTIALLY_PAID
    db.add(
        Notification(
            business_id=bill.business_id,
            invoice_id=None,
            event=event,
            message=f"{bill.bill_number}: payment of {amount} made ({bill.status.value})",
        )
    )
    return payment


def delete_bill_payment(db: Session, bill: Bill, payment: BillPayment) -> None:
    db.delete(payment)
    db.flush()
    remaining = get_amount_paid(db, bill.id)
    _recompute_bill_status(bill, remaining)