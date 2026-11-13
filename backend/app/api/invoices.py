import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_business, get_current_user
from app.core.file_storage import delete_file
from app.core.fx_rates import FxError, get_rate
from app.api.document_helpers import (
    apply_discount_update,
    build_lines,
    copy_lines,
    recalculate as _recalculate,
    resolve_currency as _resolve_currency,
    resolve_taxes as _resolve_taxes,
)
from app.core.invoice_calc import generate_invoice_number
from app.core.invoice_insights import OpenInvoice, PaidInvoice, summarise
from app.core.invoice_pdf import generate_invoice_pdf
from app.core.payment_calc import refresh_invoice_status
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.estimate import Estimate
from app.models.invoice import VOID_REASONS, Invoice, InvoiceLineItem, InvoiceLineItemTax, InvoiceStatus
from app.models.invoice_attachment import InvoiceAttachment
from app.models.user import User
from app.models.notification import Notification, NotificationEvent
from app.models.payment import Payment
from app.schemas.invoice import (
    ArchivedInvoiceOut,
    InvoiceCreate,
    InvoiceOut,
    InvoiceStatusUpdate,
    InvoiceSummaryOut,
    InvoiceUpdate,
    NextNumberOut,
)

router = APIRouter(prefix="/api/businesses/{business_id}/invoices", tags=["invoices"])

_OPEN_STATUSES = (InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.OVERDUE)
# Wave lets you keep editing an invoice until it's settled; we do the same
# (the new total just can't drop below what's already been paid).
_EDITABLE_STATUSES = (InvoiceStatus.DRAFT, *_OPEN_STATUSES)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _get_invoice_or_404(db: Session, business_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    invoice = (
        db.query(Invoice)
        .options(selectinload(Invoice.line_items).selectinload(InvoiceLineItem.taxes))
        .filter(Invoice.id == invoice_id, Invoice.business_id == business_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


def _get_invoice_or_void_404(db: Session, business_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    """An invoice, or a void one in the Archive (read-only: view, PDF, duplicate)."""
    invoice = (
        db.query(Invoice)
        .options(selectinload(Invoice.line_items).selectinload(InvoiceLineItem.taxes))
        .filter(Invoice.id == invoice_id, Invoice.business_id == business_id)
        .execution_options(include_archived=True)
        .first()
    )
    if invoice is None or (invoice.deleted_at is not None and invoice.status != InvoiceStatus.VOID):
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


def _get_customer_or_404(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.business_id == business_id).first()
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found for this business")
    return customer


def _not_archived(customer: Customer) -> Customer:
    if customer.archived_at is not None:
        raise HTTPException(status_code=400, detail=f"{customer.company or customer.name} is archived. "
                                                    "Restore it on its page first.")
    return customer


def _ensure_number_free(db: Session, business_id: uuid.UUID, number: str, exclude_id: uuid.UUID | None = None):
    q = db.query(Invoice.id).filter(
        Invoice.business_id == business_id, func.lower(Invoice.invoice_number) == number.lower()
    )
    if exclude_id is not None:
        q = q.filter(Invoice.id != exclude_id)
    if q.first() is not None:
        raise HTTPException(status_code=400, detail=f"Invoice number {number} is already used by another invoice")
    if q.filter(Invoice.deleted_at.isnot(None)).execution_options(include_archived=True).first() is not None:
        raise HTTPException(status_code=400, detail=f"Invoice number {number} is used by an invoice in the Archive")


def _apply_discount(invoice: Invoice, discount_type, discount_value, legacy_amount) -> None:
    if discount_type is not None:
        invoice.discount_type = discount_type
        invoice.discount_value = discount_value or Decimal("0")
    elif legacy_amount is not None:
        invoice.discount_type = "amount" if legacy_amount > 0 else None
        invoice.discount_value = legacy_amount


def _build_lines(items, taxes_by_id):
    return build_lines(items, taxes_by_id, InvoiceLineItem, InvoiceLineItemTax)


def _to_base(amount: Decimal, rate: Decimal | None) -> Decimal:
    return (Decimal(amount) * Decimal(rate or 1)).quantize(Decimal("0.01"))


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


@router.post("", response_model=InvoiceOut, status_code=201)
def create_invoice(
    payload: InvoiceCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Invoice:
    return new_invoice(payload, db, business)


def _without_ai(source):
    """The "ai" part of fill_source is the server's: only AI billing sets it
    and only /ai-billing/approve changes it. Whatever a browser sends is dropped."""
    if isinstance(source, dict) and "ai" in source:
        source = {k: v for k, v in source.items() if k != "ai"}
    return source


def new_invoice(payload: InvoiceCreate, db: Session, business: Business, ai: dict | None = None, on_created=None) -> Invoice:
    """Create a draft. `ai` (AI billing only) and whatever on_created(invoice)
    adds are saved in the same commit."""
    _not_archived(_get_customer_or_404(db, business.id, payload.customer_id))
    taxes = _resolve_taxes(db, business.id, payload.line_items)
    currency, rate = _resolve_currency(business, payload.currency, payload.exchange_rate)

    number = payload.invoice_number or generate_invoice_number(db, business.id)
    _ensure_number_free(db, business.id, number)

    invoice = Invoice(
        business_id=business.id,
        customer_id=payload.customer_id,
        invoice_number=number,
        status=InvoiceStatus.DRAFT,
        issue_date=payload.issue_date or date.today(),
        due_date=payload.due_date,
        title=(payload.title or "").strip() or "Invoice",
        summary=payload.summary,
        po_number=payload.po_number,
        payment_terms=payload.payment_terms,
        currency=currency,
        exchange_rate=rate,
        notes=payload.notes,
        footer=payload.footer,
        tags=payload.tags or [],
        column_settings=payload.column_settings.model_dump() if payload.column_settings else None,
        review_fields=payload.review_fields or [],
        fill_source=({**(_without_ai(payload.fill_source) or {}), "ai": ai} if ai else _without_ai(payload.fill_source)),
        discount_type=None,
        discount_value=Decimal("0"),
        amount_paid=Decimal("0"),
        line_items=_build_lines(payload.line_items, taxes),
    )
    _apply_discount(invoice, payload.discount_type, payload.discount_value, payload.discount_amount)
    _recalculate(invoice)

    db.add(invoice)
    if on_created is not None:
        db.flush()
        on_created(invoice)
    db.commit()
    return _get_invoice_or_404(db, business.id, invoice.id)


@router.get("", response_model=list[InvoiceOut])
def list_invoices(
    status: InvoiceStatus | None = Query(default=None),
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[Invoice]:
    query = (
        db.query(Invoice)
        .options(selectinload(Invoice.line_items).selectinload(InvoiceLineItem.taxes))
        .filter(Invoice.business_id == business.id)
    )
    if status is not None:
        query = query.filter(Invoice.status == status)
    return query.order_by(Invoice.created_at.desc()).all()


# Fixed paths must be declared before "/{invoice_id}" so they aren't parsed as ids.
SUMMARY_CURRENCY = "USD"


@router.get("/summary", response_model=InvoiceSummaryOut)
def invoice_summary(
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> InvoiceSummaryOut:
    open_rows = (
        db.query(Invoice).filter(Invoice.business_id == business.id, Invoice.status.in_(_OPEN_STATUSES)).all()
    )
    paid_rows = (
        db.query(Invoice.issue_date, func.max(Payment.payment_date))
        .join(Payment, Payment.invoice_id == Invoice.id)
        .filter(Invoice.business_id == business.id, Invoice.status == InvoiceStatus.PAID)
        .group_by(Invoice.id, Invoice.issue_date)
        .all()
    )
    # The summary box is shown in US dollars (like Wave). USD invoices count
    # as they are; others go through the home currency at today's USD rate.
    # If that rate can't be fetched, fall back to the home currency.
    home = business.currency or "INR"
    shown = SUMMARY_CURRENCY
    usd_rate = Decimal(1)
    if home != shown and any(inv.currency != shown for inv in open_rows):
        try:
            usd_rate = get_rate(shown, home, date.today()).rate  # noqa: DTZ011
        except FxError:
            shown = home

    def in_shown(inv: Invoice) -> Decimal:
        if inv.currency == shown:
            return Decimal(inv.amount_due)
        base = _to_base(inv.amount_due, inv.exchange_rate)
        return base if shown == home else (base / usd_rate).quantize(Decimal("0.01"))

    s = summarise(
        [OpenInvoice(inv.due_date, in_shown(inv)) for inv in open_rows],
        [PaidInvoice(issued, paid_on) for issued, paid_on in paid_rows if paid_on is not None],
        date.today(),
    )
    return InvoiceSummaryOut(
        overdue=s.overdue,
        overdue_count=s.overdue_count,
        due_next_30_days=s.due_next_30_days,
        due_next_30_days_count=s.due_next_30_days_count,
        average_days_to_pay=s.average_days_to_pay,
        currency=shown,
    )


@router.get("/next-number", response_model=NextNumberOut)
def next_invoice_number(
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> NextNumberOut:
    return NextNumberOut(invoice_number=generate_invoice_number(db, business.id))


@router.get("/archived", response_model=list[ArchivedInvoiceOut])
def list_archived_invoices(
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[ArchivedInvoiceOut]:
    """Deleted drafts (restore them or delete them for good) and void invoices
    (kept for the records), newest first."""
    rows = (
        db.query(Invoice, Customer.name, Customer.company)
        .join(Customer, Customer.id == Invoice.customer_id)
        .filter(Invoice.business_id == business.id, Invoice.deleted_at.isnot(None))
        .execution_options(include_archived=True)
        .order_by(Invoice.deleted_at.desc())
        .all()
    )
    return [
        ArchivedInvoiceOut(
            id=inv.id, invoice_number=inv.invoice_number, status=inv.status, customer_id=inv.customer_id,
            customer_name=company or name or "",
            issue_date=inv.issue_date, total=inv.total, currency=inv.currency, deleted_at=inv.deleted_at,
            made_by_ai=bool((inv.fill_source or {}).get("ai")),
            void_reason=inv.void_reason, void_reason_label=inv.void_reason_label, void_note=inv.void_note,
            voided_at=inv.voided_at, voided_by=inv.voided_by,
        )
        for inv, name, company in rows
    ]


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Invoice:
    return _get_invoice_or_void_404(db, business.id, invoice_id)


@router.patch("/{invoice_id}", response_model=InvoiceOut)
def update_invoice(
    invoice_id: uuid.UUID,
    payload: InvoiceUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Invoice:
    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    if invoice.status not in _EDITABLE_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"A {invoice.status.value.replace('_', ' ')} invoice can't be edited. Duplicate it instead.",
        )

    data = payload.model_dump(exclude_unset=True)

    if "customer_id" in data and data["customer_id"] is not None:
        picked = _get_customer_or_404(db, business.id, data["customer_id"])
        if picked.id != invoice.customer_id:
            _not_archived(picked)
        invoice.customer_id = data["customer_id"]
    if data.get("invoice_number"):
        _ensure_number_free(db, business.id, data["invoice_number"], exclude_id=invoice.id)
        invoice.invoice_number = data["invoice_number"]
    if data.get("issue_date"):
        invoice.issue_date = data["issue_date"]
    if data.get("due_date"):
        invoice.due_date = data["due_date"]
    if invoice.due_date < invoice.issue_date:
        raise HTTPException(status_code=400, detail="Payment due date can't be before the invoice date")

    for field in ("po_number", "summary", "payment_terms", "notes", "footer"):
        if field in data:
            setattr(invoice, field, data[field])
    if "title" in data:
        invoice.title = (data["title"] or "").strip() or "Invoice"
    if "tags" in data:
        invoice.tags = data["tags"] or []
    if "column_settings" in data:
        invoice.column_settings = payload.column_settings.model_dump() if payload.column_settings else None
    if "review_fields" in data:
        invoice.review_fields = data["review_fields"] or []
    if "fill_source" in data:
        # The stored "ai" part always stays (edits, refills, clearing the fill):
        # an AI invoice can't approve itself through a save.
        new_source = _without_ai(data["fill_source"])
        ai = (invoice.fill_source or {}).get("ai")
        if ai:
            new_source = {**(new_source if isinstance(new_source, dict) else {}), "ai": ai}
        invoice.fill_source = new_source

    if data.get("currency") or data.get("exchange_rate"):
        new_code = data.get("currency") or invoice.currency
        if invoice.amount_paid > 0 and new_code != invoice.currency:
            raise HTTPException(status_code=400, detail="Currency can't be changed after a payment is recorded")
        # Keep the old rate only if the currency itself didn't change.
        rate = data.get("exchange_rate") or (invoice.exchange_rate if new_code == invoice.currency else None)
        invoice.currency, invoice.exchange_rate = _resolve_currency(business, new_code, rate)

    apply_discount_update(invoice, data)

    if payload.line_items is not None:
        taxes = _resolve_taxes(db, business.id, payload.line_items)
        invoice.line_items.clear()
        db.flush()
        invoice.line_items = _build_lines(payload.line_items, taxes)

    _recalculate(invoice)
    if invoice.total < invoice.amount_paid:
        raise HTTPException(
            status_code=400,
            detail=f"The new total ({invoice.total}) is less than what's already been paid ({invoice.amount_paid})",
        )
    refresh_invoice_status(invoice)

    db.commit()
    return _get_invoice_or_404(db, business.id, invoice.id)


@router.delete("/{invoice_id}", status_code=204)
def delete_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    """Delete = move to the Archive. Only drafts (never sent, so not yet a
    record): they can be restored from there, or deleted permanently. A sent
    invoice is voided instead (POST /void)."""
    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    _check_deletable(db, invoice)
    # An estimate converted into this invoice can be converted again meanwhile.
    db.query(Estimate).filter(Estimate.converted_invoice_id == invoice.id).update(
        {Estimate.converted_invoice_id: None}, synchronize_session=False
    )
    invoice.deleted_at = datetime.now(timezone.utc)
    invoice.restored_at = None
    db.commit()


def _has_payments(db: Session, invoice: Invoice) -> bool:
    return Decimal(invoice.amount_paid or 0) != 0 or (
        db.query(Payment.id).filter(Payment.invoice_id == invoice.id).first() is not None)


def _check_deletable(db: Session, invoice: Invoice) -> None:
    # Only a draft can be deleted: a sent invoice is a record (its number was
    # issued), so it's voided instead and kept.
    if invoice.status != InvoiceStatus.DRAFT:
        if _has_payments(db, invoice):
            raise HTTPException(status_code=400, detail=(
                "This invoice has payments recorded, so it can't be deleted or voided. "
                "Delete the payments first if they were recorded by mistake."))
        raise HTTPException(status_code=400, detail=(
            "Only draft invoices can be deleted. A sent invoice is voided instead "
            "(it's kept in the Archive with its number, for your records)."))


VOIDABLE = (InvoiceStatus.SENT, InvoiceStatus.VIEWED, InvoiceStatus.OVERDUE)


class VoidInvoiceIn(BaseModel):
    reason: str = Field(pattern="^(wrong_details|duplicate|customer_cancelled|other)$")
    note: str | None = Field(default=None, max_length=500)


@router.post("/{invoice_id}/void", response_model=InvoiceOut)
def void_invoice(
    invoice_id: uuid.UUID,
    payload: VoidInvoiceIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
    user: User = Depends(get_current_user),
) -> Invoice:
    """Take back a sent invoice: status Void, with a reason. It moves to the
    Archive and stays there for the records (no restore, no delete); its
    number is never used again. Its reminders stop."""
    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    if invoice.status == InvoiceStatus.DRAFT:
        raise HTTPException(status_code=400, detail="This is a draft: delete it instead (a draft was never sent, so there's nothing to void).")
    if _has_payments(db, invoice):
        raise HTTPException(status_code=400, detail=(
            "This invoice has payments recorded, so it can't be voided. "
            "Delete the payments first if they were recorded by mistake."))
    if invoice.status not in VOIDABLE:
        raise HTTPException(status_code=400, detail=f"A {invoice.status.value.replace('_', ' ')} invoice can't be voided.")
    note = (payload.note or "").strip() or None
    if payload.reason == "other" and not note:
        raise HTTPException(status_code=400, detail="Write a short note saying why (the reason is \"Other\").")
    now = datetime.now(timezone.utc)
    db.query(Estimate).filter(Estimate.converted_invoice_id == invoice.id).update(
        {Estimate.converted_invoice_id: None}, synchronize_session=False
    )
    invoice.status = InvoiceStatus.VOID
    invoice.void_reason, invoice.void_note = payload.reason, note
    invoice.voided_at, invoice.voided_by = now, user.full_name or user.email
    invoice.deleted_at, invoice.restored_at = now, None
    db.add(Notification(business_id=business.id, invoice_id=invoice.id, event=NotificationEvent.INVOICE_VOIDED,
                        message=f"{invoice.invoice_number} voided by {user.email}: {VOID_REASONS[payload.reason]}"))
    db.commit()
    return _get_invoice_or_void_404(db, business.id, invoice.id)


def purge_invoice(db: Session, invoice: Invoice) -> None:
    """Delete for good: the invoice, its attachments and reminder history."""
    from app.models.reminder import ReminderLog

    db.query(ReminderLog).filter(ReminderLog.invoice_id == invoice.id).delete(synchronize_session=False)
    db.query(Notification).filter(Notification.invoice_id == invoice.id).update(
        {Notification.invoice_id: None}, synchronize_session=False
    )
    db.query(Estimate).filter(Estimate.converted_invoice_id == invoice.id).update(
        {Estimate.converted_invoice_id: None}, synchronize_session=False
    )
    for att in db.query(InvoiceAttachment).filter(InvoiceAttachment.invoice_id == invoice.id).all():
        delete_file(att.file_path)
        db.delete(att)
    db.delete(invoice)
    db.commit()


def _get_archived_or_404(db: Session, business_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    invoice = (
        db.query(Invoice)
        .options(selectinload(Invoice.line_items).selectinload(InvoiceLineItem.taxes))
        .filter(Invoice.id == invoice_id, Invoice.business_id == business_id, Invoice.deleted_at.isnot(None))
        .execution_options(include_archived=True)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="This invoice isn't in the Archive")
    return invoice


@router.post("/{invoice_id}/restore", response_model=InvoiceOut)
def restore_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Invoice:
    """Bring an archived invoice back exactly as it was."""
    from app.core.billed_periods import business_billing_lock, overlapping_invoice

    with business_billing_lock(business.id):
        invoice = _get_archived_or_404(db, business.id, invoice_id)
        if invoice.status == InvoiceStatus.VOID:
            raise HTTPException(status_code=400, detail=(
                f"{invoice.invoice_number} is void, so it stays in the Archive for your records. "
                "To bill again, Duplicate it (that makes a new invoice with a new number)."))
        fs = invoice.fill_source or {}
        if fs.get("period_start") and fs.get("period_end"):
            # Its hours may have been billed again while it was archived.
            other = overlapping_invoice(db, business.id, invoice.customer_id, fs.get("proposal_label") or "",
                                        fs.get("period_start"), fs.get("period_end"),
                                        [li.name for li in invoice.line_items], exclude_id=invoice.id)
            if other is not None:
                raise HTTPException(status_code=409, detail=(
                    f"{other.invoice_number} already bills these hours, so {invoice.invoice_number} can't be restored "
                    f"(it would bill them twice). Delete or cancel {other.invoice_number} first."))
        invoice.deleted_at = None
        invoice.restored_at = datetime.now(timezone.utc)
        db.commit()
    return _get_invoice_or_404(db, business.id, invoice_id)


@router.delete("/{invoice_id}/permanent", status_code=204)
def delete_invoice_permanently(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    """Only from the Archive, and only drafts. Can't be undone. A void
    invoice is a record: it's kept."""
    invoice = _get_archived_or_404(db, business.id, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(status_code=400, detail=(
            f"{invoice.invoice_number} was sent, so it's kept for your records and can't be deleted permanently."))
    purge_invoice(db, invoice)


# PAID and PARTIALLY_PAID are deliberately not settable here — they are
# derived from recorded payments (app/core/payment_calc.py).
_ALLOWED_TRANSITIONS: dict[InvoiceStatus, set[InvoiceStatus]] = {
    # Taking a sent invoice back is POST /void (with a reason), not a status change.
    InvoiceStatus.DRAFT: {InvoiceStatus.SENT},
    InvoiceStatus.SENT: {InvoiceStatus.VIEWED, InvoiceStatus.OVERDUE},
    InvoiceStatus.VIEWED: {InvoiceStatus.OVERDUE},
    InvoiceStatus.PARTIALLY_PAID: {InvoiceStatus.OVERDUE},
    InvoiceStatus.OVERDUE: set(),
    InvoiceStatus.PAID: set(),
    InvoiceStatus.CANCELLED: set(),
    InvoiceStatus.VOID: set(),
}


@router.post("/{invoice_id}/status", response_model=InvoiceOut)
def update_invoice_status(
    invoice_id: uuid.UUID,
    payload: InvoiceStatusUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
    user: User = Depends(get_current_user),
) -> Invoice:
    invoice = _get_invoice_or_404(db, business.id, invoice_id)

    if payload.status in (InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID):
        raise HTTPException(
            status_code=400,
            detail=(
                "Paid/partially-paid status is derived from recorded payments — "
                "use POST /invoices/{invoice_id}/payments instead of setting status directly."
            ),
        )
    if payload.status == InvoiceStatus.SENT and ((invoice.fill_source or {}).get("ai") or {}).get("awaiting_approval"):
        raise HTTPException(status_code=400, detail="This invoice was made by AI billing. Approve it first.")
    if payload.status not in _ALLOWED_TRANSITIONS.get(invoice.status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot move invoice from '{invoice.status.value}' to '{payload.status.value}'",
        )

    invoice.status = payload.status
    if payload.status == InvoiceStatus.VIEWED:
        db.add(
            Notification(
                business_id=business.id,
                invoice_id=invoice.id,
                event=NotificationEvent.INVOICE_VIEWED,
                message=f"{invoice.invoice_number} was viewed",
            )
        )
    elif payload.status == InvoiceStatus.OVERDUE:
        db.add(
            Notification(
                business_id=business.id,
                invoice_id=invoice.id,
                event=NotificationEvent.INVOICE_OVERDUE,
                message=f"{invoice.invoice_number} marked overdue",
            )
        )
    elif payload.status == InvoiceStatus.SENT:
        db.add(Notification(business_id=business.id, invoice_id=invoice.id, event=NotificationEvent.INVOICE_SENT,
                            message=f"{invoice.invoice_number} marked as sent by {user.email}"))

    db.commit()
    return _get_invoice_or_404(db, business.id, invoice.id)


@router.post("/{invoice_id}/duplicate", response_model=InvoiceOut, status_code=201)
def duplicate_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Invoice:
    original = _get_invoice_or_void_404(db, business.id, invoice_id)  # "bill again" after a void
    _not_archived(_get_customer_or_404(db, business.id, original.customer_id))

    lines = copy_lines(original.line_items, InvoiceLineItem, InvoiceLineItemTax)

    today = date.today()
    term_days = max(0, (original.due_date - original.issue_date).days)
    duplicate = Invoice(
        business_id=business.id,
        customer_id=original.customer_id,
        invoice_number=generate_invoice_number(db, business.id),
        status=InvoiceStatus.DRAFT,
        issue_date=today,
        due_date=today + timedelta(days=term_days),
        title=original.title,
        summary=original.summary,
        po_number=original.po_number,
        payment_terms=original.payment_terms,
        currency=original.currency,
        exchange_rate=original.exchange_rate,
        discount_type=original.discount_type,
        discount_value=original.discount_value,
        notes=original.notes,
        footer=original.footer,
        tags=list(original.tags or []),
        column_settings=original.column_settings,
        amount_paid=Decimal("0"),
        line_items=lines,
    )
    _recalculate(duplicate)
    db.add(duplicate)
    db.commit()
    return _get_invoice_or_404(db, business.id, duplicate.id)


@router.get("/{invoice_id}/pdf")
def get_invoice_pdf(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Response:
    invoice = _get_invoice_or_void_404(db, business.id, invoice_id)
    customer = db.query(Customer).filter(Customer.id == invoice.customer_id).first()

    pdf_bytes = generate_invoice_pdf(invoice, business, customer)
    safe = "".join(c for c in invoice.invoice_number if c.isalnum() or c in "-_") or "invoice"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe}.pdf"'},
    )


# ---------------------------------------------------------------- email the invoice


class EmailInvoiceIn(BaseModel):
    from_id: str = Field(min_length=1, max_length=64)  # a connected mailbox's id, or "env"
    to: list[str] = Field(min_length=1, max_length=10)
    cc: list[str] = Field(default_factory=list, max_length=10)
    subject: str = Field(min_length=1, max_length=300)
    message: str = Field(default="", max_length=10000)


@router.get("/{invoice_id}/email")
def email_invoice_form(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> dict:
    """The "Send by email" dialog, filled in from the invoice, plus what was sent before."""
    from app.core import invoice_email as IE

    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    return {**IE.defaults(db, business, invoice), "history": [IE.as_dict(r) for r in IE.history(db, invoice)]}


@router.post("/{invoice_id}/email")
def email_invoice(
    invoice_id: uuid.UUID,
    payload: EmailInvoiceIn,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
    user: User = Depends(get_current_user),
) -> dict:
    """Email the invoice (PDF attached) from a connected mailbox. A draft becomes Sent."""
    from app.core import invoice_email as IE

    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    try:
        record = IE.send(db, business, user.email, invoice, sender_id=payload.from_id, to=payload.to, cc=payload.cc,
                         subject=payload.subject, message=payload.message)
    except IE.EmailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.refresh(invoice)
    return {"email": IE.as_dict(record), "invoice_status": invoice.status.value}



class InvoiceRemindersIn(BaseModel):
    paused: bool


@router.get("/{invoice_id}/reminders")
def invoice_reminders(invoice_id: uuid.UUID, db: Session = Depends(get_db),
                      business: Business = Depends(get_current_business)) -> dict:
    """Payment reminders for this invoice: on / paused, the next one, what went."""
    from app.core import payment_reminders as PR

    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    return PR.next_for(db, business, invoice, PR.local_now().date())


@router.post("/{invoice_id}/reminders")
def pause_invoice_reminders(invoice_id: uuid.UUID, payload: InvoiceRemindersIn, db: Session = Depends(get_db),
                            business: Business = Depends(get_current_business)) -> dict:
    from app.core import payment_reminders as PR

    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    invoice.reminders_paused = payload.paused
    db.commit()
    db.refresh(invoice)
    return PR.next_for(db, business, invoice, PR.local_now().date())
