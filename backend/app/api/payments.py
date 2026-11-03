import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.payment_calc import delete_payment, record_payment
from app.db.session import get_db
from app.models.business import Business
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.schemas.payment import PaymentCreate, PaymentOut

router = APIRouter(prefix="/api/businesses/{business_id}/invoices/{invoice_id}/payments", tags=["payments"])


def _get_invoice_or_404(db: Session, business_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.business_id == business_id).first()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


def _get_payment_or_404(db: Session, invoice_id: uuid.UUID, payment_id: uuid.UUID) -> Payment:
    payment = db.query(Payment).filter(Payment.id == payment_id, Payment.invoice_id == invoice_id).first()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment


@router.post("", response_model=PaymentOut, status_code=201)
def create_payment(
    invoice_id: uuid.UUID,
    payload: PaymentCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> Payment:
    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    try:
        payment = record_payment(
            db,
            invoice,
            amount=payload.amount,
            payment_date=payload.payment_date or date.today(),
            method=payload.method,
            reference=payload.reference,
            notes=payload.notes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    db.commit()
    db.refresh(payment)
    return payment


@router.get("", response_model=list[PaymentOut])
def list_payments(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[Payment]:
    _get_invoice_or_404(db, business.id, invoice_id)
    return (
        db.query(Payment)
        .filter(Payment.invoice_id == invoice_id)
        .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        .all()
    )


@router.delete("/{payment_id}", status_code=204)
def void_payment(
    invoice_id: uuid.UUID,
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    invoice = _get_invoice_or_404(db, business.id, invoice_id)
    payment = _get_payment_or_404(db, invoice_id, payment_id)
    delete_payment(db, invoice, payment)
    db.commit()