import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_business
from app.api.document_helpers import (
    apply_discount_update,
    build_lines,
    copy_lines,
    recalculate,
    resolve_currency,
    resolve_taxes,
)
from app.core.estimate_calc import generate_estimate_number
from app.core.file_storage import delete_file
from app.core.invoice_calc import generate_invoice_number
from app.core.invoice_pdf import generate_estimate_pdf
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.estimate import Estimate, EstimateLineItem, EstimateLineItemTax, EstimateStatus
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceLineItemTax, InvoiceStatus
from app.models.invoice_attachment import EstimateAttachment
from app.schemas.estimate import (
    EstimateCreate,
    EstimateNextNumberOut,
    EstimateOut,
    EstimateStatusUpdate,
    EstimateUpdate,
)

router = APIRouter(prefix="/api/businesses/{business_id}/estimates", tags=["estimates"])

DEFAULT_VALID_DAYS = 30


def _get_estimate_or_404(db: Session, business_id: uuid.UUID, estimate_id: uuid.UUID) -> Estimate:
    estimate = (
        db.query(Estimate)
        .options(selectinload(Estimate.line_items).selectinload(EstimateLineItem.taxes))
        .filter(Estimate.id == estimate_id, Estimate.business_id == business_id)
        .first()
    )
    if estimate is None:
        raise HTTPException(status_code=404, detail="Estimate not found")
    return estimate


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
    q = db.query(Estimate.id).filter(
        Estimate.business_id == business_id, func.lower(Estimate.estimate_number) == number.lower()
    )
    if exclude_id is not None:
        q = q.filter(Estimate.id != exclude_id)
    if q.first() is not None:
        raise HTTPException(status_code=400, detail=f"Estimate number {number} is already used by another estimate")


def _lines(items, taxes):
    return build_lines(items, taxes, EstimateLineItem, EstimateLineItemTax)


# --------------------------------------------------------------------------
# CRUD
# --------------------------------------------------------------------------


@router.post("", response_model=EstimateOut, status_code=201)
def create_estimate(
    payload: EstimateCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    _not_archived(_get_customer_or_404(db, business.id, payload.customer_id))
    taxes = resolve_taxes(db, business.id, payload.line_items)
    currency, rate = resolve_currency(business, payload.currency, payload.exchange_rate)

    number = payload.estimate_number or generate_estimate_number(db, business.id)
    _ensure_number_free(db, business.id, number)
    issue = payload.issue_date or date.today()

    estimate = Estimate(
        business_id=business.id,
        customer_id=payload.customer_id,
        estimate_number=number,
        status=EstimateStatus.DRAFT,
        issue_date=issue,
        expiry_date=payload.expiry_date or (issue + timedelta(days=DEFAULT_VALID_DAYS)),
        title=(payload.title or "").strip() or "Estimate",
        summary=payload.summary,
        customer_ref=payload.customer_ref,
        validity_terms=payload.validity_terms or ("net_30" if payload.expiry_date is None else None),
        currency=currency,
        exchange_rate=rate,
        notes=payload.notes,
        footer=payload.footer,
        tags=payload.tags or [],
        column_settings=payload.column_settings.model_dump() if payload.column_settings else None,
        discount_type=None,
        discount_value=Decimal("0"),
        line_items=_lines(payload.line_items, taxes),
    )
    if payload.discount_type is not None:
        estimate.discount_type = payload.discount_type
        estimate.discount_value = payload.discount_value or Decimal("0")
    elif payload.discount_amount > 0:
        estimate.discount_type, estimate.discount_value = "amount", payload.discount_amount
    recalculate(estimate)

    db.add(estimate)
    db.commit()
    return _get_estimate_or_404(db, business.id, estimate.id)


@router.get("", response_model=list[EstimateOut])
def list_estimates(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[Estimate]:
    return (
        db.query(Estimate)
        .options(selectinload(Estimate.line_items).selectinload(EstimateLineItem.taxes))
        .filter(Estimate.business_id == business.id)
        .order_by(Estimate.created_at.desc())
        .all()
    )


# Declared before "/{estimate_id}" so "next-number" isn't parsed as an id.
@router.get("/next-number", response_model=EstimateNextNumberOut)
def next_estimate_number(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> EstimateNextNumberOut:
    return EstimateNextNumberOut(estimate_number=generate_estimate_number(db, business.id))


@router.get("/{estimate_id}", response_model=EstimateOut)
def get_estimate(
    estimate_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    return _get_estimate_or_404(db, business.id, estimate_id)


@router.patch("/{estimate_id}", response_model=EstimateOut)
def update_estimate(
    estimate_id: uuid.UUID,
    payload: EstimateUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    estimate = _get_estimate_or_404(db, business.id, estimate_id)
    if estimate.converted_invoice_id is not None:
        raise HTTPException(status_code=400, detail="This estimate was converted to an invoice and can't be edited")

    data = payload.model_dump(exclude_unset=True)
    if data.get("customer_id"):
        picked = _get_customer_or_404(db, business.id, data["customer_id"])
        if picked.id != estimate.customer_id:
            _not_archived(picked)
        estimate.customer_id = data["customer_id"]
    if data.get("estimate_number"):
        _ensure_number_free(db, business.id, data["estimate_number"], exclude_id=estimate.id)
        estimate.estimate_number = data["estimate_number"]
    if data.get("issue_date"):
        estimate.issue_date = data["issue_date"]
    if "expiry_date" in data:
        estimate.expiry_date = data["expiry_date"]
    if estimate.expiry_date and estimate.expiry_date < estimate.issue_date:
        raise HTTPException(status_code=400, detail="Valid until can't be before the estimate date")

    for field in ("customer_ref", "summary", "validity_terms", "notes", "footer"):
        if field in data:
            setattr(estimate, field, data[field])
    if "title" in data:
        estimate.title = (data["title"] or "").strip() or "Estimate"
    if "tags" in data:
        estimate.tags = data["tags"] or []
    if "column_settings" in data:
        estimate.column_settings = payload.column_settings.model_dump() if payload.column_settings else None

    if data.get("currency") or data.get("exchange_rate"):
        new_code = data.get("currency") or estimate.currency
        rate = data.get("exchange_rate") or (estimate.exchange_rate if new_code == estimate.currency else None)
        estimate.currency, estimate.exchange_rate = resolve_currency(business, new_code, rate)

    apply_discount_update(estimate, data)

    if payload.line_items is not None:
        taxes = resolve_taxes(db, business.id, payload.line_items)
        estimate.line_items.clear()
        db.flush()
        estimate.line_items = _lines(payload.line_items, taxes)

    recalculate(estimate)
    db.commit()
    return _get_estimate_or_404(db, business.id, estimate.id)


@router.delete("/{estimate_id}", status_code=204)
def delete_estimate(
    estimate_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    estimate = _get_estimate_or_404(db, business.id, estimate_id)
    if estimate.converted_invoice_id is not None:
        raise HTTPException(
            status_code=400, detail="This estimate was converted to an invoice, so it's kept for your records"
        )
    for att in db.query(EstimateAttachment).filter(EstimateAttachment.estimate_id == estimate.id).all():
        delete_file(att.file_path)
        db.delete(att)
    db.delete(estimate)
    db.commit()


# --------------------------------------------------------------------------
# Status, duplicate, convert, PDF
# --------------------------------------------------------------------------

_ALLOWED_TRANSITIONS: dict[EstimateStatus, set[EstimateStatus]] = {
    EstimateStatus.DRAFT: {EstimateStatus.SENT},
    EstimateStatus.SENT: {EstimateStatus.ACCEPTED, EstimateStatus.DECLINED},
    # Customers change their minds — let either answer be corrected.
    EstimateStatus.ACCEPTED: {EstimateStatus.DECLINED},
    EstimateStatus.DECLINED: {EstimateStatus.ACCEPTED},
}


@router.post("/{estimate_id}/status", response_model=EstimateOut)
def update_estimate_status(
    estimate_id: uuid.UUID,
    payload: EstimateStatusUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    estimate = _get_estimate_or_404(db, business.id, estimate_id)
    if estimate.converted_invoice_id is not None:
        raise HTTPException(status_code=400, detail="This estimate was already converted to an invoice")
    if payload.status not in _ALLOWED_TRANSITIONS.get(estimate.status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot move estimate from '{estimate.status.value}' to '{payload.status.value}'",
        )
    estimate.status = payload.status
    db.commit()
    return _get_estimate_or_404(db, business.id, estimate.id)


@router.post("/{estimate_id}/duplicate", response_model=EstimateOut, status_code=201)
def duplicate_estimate(
    estimate_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    original = _get_estimate_or_404(db, business.id, estimate_id)
    _not_archived(_get_customer_or_404(db, business.id, original.customer_id))
    today = date.today()
    valid_days = (
        (original.expiry_date - original.issue_date).days if original.expiry_date else DEFAULT_VALID_DAYS
    )
    copy = Estimate(
        business_id=business.id,
        customer_id=original.customer_id,
        estimate_number=generate_estimate_number(db, business.id),
        status=EstimateStatus.DRAFT,
        issue_date=today,
        expiry_date=today + timedelta(days=max(0, valid_days)),
        title=original.title,
        summary=original.summary,
        customer_ref=original.customer_ref,
        validity_terms=original.validity_terms,
        currency=original.currency,
        exchange_rate=original.exchange_rate,
        discount_type=original.discount_type,
        discount_value=original.discount_value,
        notes=original.notes,
        footer=original.footer,
        tags=list(original.tags or []),
        column_settings=original.column_settings,
        line_items=copy_lines(original.line_items, EstimateLineItem, EstimateLineItemTax),
    )
    recalculate(copy)
    db.add(copy)
    db.commit()
    return _get_estimate_or_404(db, business.id, copy.id)


@router.post("/{estimate_id}/convert-to-invoice", response_model=EstimateOut, status_code=201)
def convert_estimate_to_invoice(
    estimate_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Estimate:
    """Creates a draft invoice carrying over everything on the estimate —
    customer, items with their taxes, discount, currency, notes, footer,
    tags and column layout. The customer reference becomes the invoice's
    P.O./S.O. number. Like Wave, any estimate can be converted once."""
    estimate = _get_estimate_or_404(db, business.id, estimate_id)
    if estimate.converted_invoice_id is not None:
        raise HTTPException(status_code=400, detail="This estimate has already been converted")
    _not_archived(_get_customer_or_404(db, business.id, estimate.customer_id))

    today = date.today()
    invoice = Invoice(
        business_id=business.id,
        customer_id=estimate.customer_id,
        invoice_number=generate_invoice_number(db, business.id),
        status=InvoiceStatus.DRAFT,
        issue_date=today,
        due_date=today + timedelta(days=15),
        payment_terms="net_15",
        title="Invoice",
        summary=estimate.summary,
        po_number=estimate.customer_ref,
        currency=estimate.currency,
        exchange_rate=estimate.exchange_rate,
        discount_type=estimate.discount_type,
        discount_value=estimate.discount_value,
        notes=estimate.notes,
        footer=estimate.footer,
        tags=list(estimate.tags or []),
        column_settings=estimate.column_settings,
        amount_paid=Decimal("0"),
        line_items=copy_lines(estimate.line_items, InvoiceLineItem, InvoiceLineItemTax),
    )
    recalculate(invoice)
    db.add(invoice)
    db.flush()  # get invoice.id before linking it back to the estimate

    estimate.converted_invoice_id = invoice.id
    if estimate.status in (EstimateStatus.DRAFT, EstimateStatus.SENT):
        estimate.status = EstimateStatus.ACCEPTED  # converting means the customer said yes
    db.commit()
    return _get_estimate_or_404(db, business.id, estimate.id)


@router.get("/{estimate_id}/pdf")
def get_estimate_pdf(
    estimate_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Response:
    estimate = _get_estimate_or_404(db, business.id, estimate_id)
    customer = db.query(Customer).filter(Customer.id == estimate.customer_id).first()
    pdf_bytes = generate_estimate_pdf(estimate, business, customer)
    safe = "".join(c for c in estimate.estimate_number if c.isalnum() or c in "-_") or "estimate"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe}.pdf"'},
    )
