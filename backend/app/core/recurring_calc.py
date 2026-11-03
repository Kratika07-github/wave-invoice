import uuid
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from sqlalchemy.orm import Session

from app.core.invoice_calc import calculate_invoice_totals, calculate_line_total, generate_invoice_number
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus
from app.models.recurring_invoice import RecurringFrequency, RecurringInvoice, RecurringInvoiceStatus


def advance_date(d: date, frequency: RecurringFrequency) -> date:
    """Returns the next occurrence after d for the given frequency.
    Uses dateutil.relativedelta for monthly/yearly so month-end dates behave
    correctly (e.g. Jan 31 -> Feb 28, not an error or a silent Mar 3)."""
    if frequency == RecurringFrequency.DAILY:
        return d + timedelta(days=1)
    if frequency == RecurringFrequency.WEEKLY:
        return d + timedelta(weeks=1)
    if frequency == RecurringFrequency.MONTHLY:
        return d + relativedelta(months=1)
    if frequency == RecurringFrequency.YEARLY:
        return d + relativedelta(years=1)
    raise ValueError(f"Unknown frequency: {frequency}")


def _business_currency(db: Session, business_id: uuid.UUID) -> str:
    from app.models.business import Business

    business = db.query(Business).filter(Business.id == business_id).first()
    return (business.currency if business else None) or "INR"


def generate_invoice_from_recurring(
    db: Session, recurring: RecurringInvoice, business_id: uuid.UUID
) -> Invoice:
    """Creates one real Invoice from a recurring template's current state,
    using today as the issue date. Does NOT advance next_run_date or commit —
    that's the caller's job, so callers can decide when to persist."""
    line_items = []
    line_totals = []
    for idx, template_item in enumerate(recurring.line_items):
        line_total = calculate_line_total(template_item.quantity, template_item.unit_price)
        line_items.append(
            InvoiceLineItem(
                product_service_id=template_item.product_service_id,
                description=template_item.description,
                quantity=template_item.quantity,
                unit_price=template_item.unit_price,
                line_total=line_total,
                sort_order=idx,
            )
        )
        line_totals.append(line_total)

    subtotal, total = calculate_invoice_totals(line_totals, recurring.discount_amount)
    issue_date = date.today()

    invoice = Invoice(
        business_id=business_id,
        customer_id=recurring.customer_id,
        invoice_number=generate_invoice_number(db, business_id),
        status=InvoiceStatus.DRAFT,
        issue_date=issue_date,
        due_date=issue_date + timedelta(days=recurring.due_days),
        subtotal=subtotal,
        discount_amount=recurring.discount_amount,
        discount_type="amount" if recurring.discount_amount > 0 else None,
        discount_value=recurring.discount_amount,
        total=total,
        currency=_business_currency(db, business_id),
        title="Invoice",
        notes=recurring.notes,
        line_items=line_items,
    )
    db.add(invoice)
    # Flush so the next generated invoice in the same run sees this number
    # (the session has autoflush off, so otherwise two invoices could get
    # the same number).
    db.flush()
    return invoice


def generate_due_invoices_for_business(db: Session, business_id: uuid.UUID) -> list[Invoice]:
    """Finds every ACTIVE recurring template for this business whose
    next_run_date has arrived, generates an invoice for each, and advances
    next_run_date past today. A template past its end_date is skipped
    (left ACTIVE but simply produces nothing further).
    """
    today = date.today()
    due_templates = (
        db.query(RecurringInvoice)
        .filter(
            RecurringInvoice.business_id == business_id,
            RecurringInvoice.status == RecurringInvoiceStatus.ACTIVE,
            RecurringInvoice.next_run_date <= today,
        )
        .all()
    )

    generated: list[Invoice] = []
    for recurring in due_templates:
        if recurring.end_date is not None and recurring.next_run_date > recurring.end_date:
            continue

        invoice = generate_invoice_from_recurring(db, recurring, business_id)
        generated.append(invoice)
        recurring.next_run_date = advance_date(recurring.next_run_date, recurring.frequency)

    db.commit()
    for invoice in generated:
        db.refresh(invoice)
    return generated