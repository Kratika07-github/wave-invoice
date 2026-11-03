import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_business
from app.core.recurring_calc import generate_due_invoices_for_business, generate_invoice_from_recurring
from app.db.session import get_db
from app.models.business import Business
from app.models.customer import Customer
from app.models.recurring_invoice import (
    RecurringInvoice,
    RecurringInvoiceLineItem,
    RecurringInvoiceStatus,
)
from app.schemas.recurring_invoice import (
    GenerateResultOut,
    RecurringInvoiceCreate,
    RecurringInvoiceOut,
    RecurringInvoiceStatusUpdate,
    RecurringInvoiceUpdate,
)

router = APIRouter(prefix="/api/businesses/{business_id}/recurring-invoices", tags=["recurring-invoices"])


def _get_recurring_or_404(db: Session, business_id: uuid.UUID, recurring_id: uuid.UUID) -> RecurringInvoice:
    recurring = (
        db.query(RecurringInvoice)
        .options(selectinload(RecurringInvoice.line_items))
        .filter(RecurringInvoice.id == recurring_id, RecurringInvoice.business_id == business_id)
        .first()
    )
    if recurring is None:
        raise HTTPException(status_code=404, detail="Recurring invoice schedule not found")
    return recurring


def _get_customer_or_404(db: Session, business_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.business_id == business_id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found for this business")
    return customer


def _build_line_items(payload_items) -> list[RecurringInvoiceLineItem]:
    return [
        RecurringInvoiceLineItem(
            product_service_id=item.product_service_id,
            description=item.description,
            quantity=item.quantity,
            unit_price=item.unit_price,
            sort_order=idx,
        )
        for idx, item in enumerate(payload_items)
    ]


@router.post("", response_model=RecurringInvoiceOut, status_code=201)
def create_recurring_invoice(
    payload: RecurringInvoiceCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> RecurringInvoice:
    _get_customer_or_404(db, business.id, payload.customer_id)

    recurring = RecurringInvoice(
        business_id=business.id,
        customer_id=payload.customer_id,
        frequency=payload.frequency,
        status=RecurringInvoiceStatus.ACTIVE,
        start_date=payload.start_date,
        end_date=payload.end_date,
        next_run_date=payload.start_date,
        due_days=payload.due_days,
        discount_amount=payload.discount_amount,
        notes=payload.notes,
        line_items=_build_line_items(payload.line_items),
    )
    db.add(recurring)
    db.commit()
    db.refresh(recurring)
    return recurring


@router.get("", response_model=list[RecurringInvoiceOut])
def list_recurring_invoices(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> list[RecurringInvoice]:
    return (
        db.query(RecurringInvoice)
        .options(selectinload(RecurringInvoice.line_items))
        .filter(RecurringInvoice.business_id == business.id)
        .order_by(RecurringInvoice.created_at.desc())
        .all()
    )


@router.get("/{recurring_id}", response_model=RecurringInvoiceOut)
def get_recurring_invoice(
    recurring_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> RecurringInvoice:
    return _get_recurring_or_404(db, business.id, recurring_id)


@router.patch("/{recurring_id}", response_model=RecurringInvoiceOut)
def update_recurring_invoice(
    recurring_id: uuid.UUID,
    payload: RecurringInvoiceUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> RecurringInvoice:
    recurring = _get_recurring_or_404(db, business.id, recurring_id)
    if recurring.status == RecurringInvoiceStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="Cannot edit a cancelled recurring schedule")

    data = payload.model_dump(exclude_unset=True)

    if "customer_id" in data:
        _get_customer_or_404(db, business.id, data["customer_id"])
        recurring.customer_id = data["customer_id"]
    if "frequency" in data:
        recurring.frequency = data["frequency"]
    if "end_date" in data:
        recurring.end_date = data["end_date"]
    if "due_days" in data:
        recurring.due_days = data["due_days"]
    if "discount_amount" in data:
        recurring.discount_amount = data["discount_amount"]
    if "notes" in data:
        recurring.notes = data["notes"]
    if "line_items" in data:
        recurring.line_items.clear()
        db.flush()
        recurring.line_items = _build_line_items(payload.line_items)

    db.commit()
    db.refresh(recurring)
    return recurring


@router.delete("/{recurring_id}", status_code=204)
def delete_recurring_invoice(
    recurring_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    recurring = _get_recurring_or_404(db, business.id, recurring_id)
    db.delete(recurring)
    db.commit()


_ALLOWED_TRANSITIONS: dict[RecurringInvoiceStatus, set[RecurringInvoiceStatus]] = {
    RecurringInvoiceStatus.ACTIVE: {RecurringInvoiceStatus.PAUSED, RecurringInvoiceStatus.CANCELLED},
    RecurringInvoiceStatus.PAUSED: {RecurringInvoiceStatus.ACTIVE, RecurringInvoiceStatus.CANCELLED},
    RecurringInvoiceStatus.CANCELLED: set(),
}


@router.post("/{recurring_id}/status", response_model=RecurringInvoiceOut)
def update_recurring_invoice_status(
    recurring_id: uuid.UUID,
    payload: RecurringInvoiceStatusUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> RecurringInvoice:
    recurring = _get_recurring_or_404(db, business.id, recurring_id)

    if payload.status not in _ALLOWED_TRANSITIONS.get(recurring.status, set()):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot move recurring schedule from '{recurring.status.value}' to '{payload.status.value}'",
        )

    recurring.status = payload.status
    db.commit()
    db.refresh(recurring)
    return recurring


@router.post("/{recurring_id}/generate-now", response_model=GenerateResultOut)
def generate_now(
    recurring_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> GenerateResultOut:
    """Manually generates one invoice from this template right now, regardless
    of next_run_date — useful for testing and for 'bill this client today,
    outside the normal schedule' situations. Advances next_run_date same as
    the automatic path would, so the regular schedule isn't disrupted.
    """
    recurring = _get_recurring_or_404(db, business.id, recurring_id)
    if recurring.status != RecurringInvoiceStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="Only an active recurring schedule can generate invoices")

    invoice = generate_invoice_from_recurring(db, recurring, business.id)
    from app.core.recurring_calc import advance_date

    recurring.next_run_date = advance_date(recurring.next_run_date, recurring.frequency)
    db.commit()
    db.refresh(invoice)

    return GenerateResultOut(generated_invoice_ids=[invoice.id], count=1)


@router.post("/run-due", response_model=GenerateResultOut)
def run_due(
    db: Session = Depends(get_db), business: Business = Depends(get_current_business)
) -> GenerateResultOut:
    """Processes every active schedule for this business whose next_run_date
    has arrived. This is the endpoint a real scheduler (cron/Celery beat,
    added in Phase 8) would call once a day — exposed manually here since
    there's no scheduler infrastructure yet in this phase.
    """
    invoices = generate_due_invoices_for_business(db, business.id)
    return GenerateResultOut(generated_invoice_ids=[inv.id for inv in invoices], count=len(invoices))