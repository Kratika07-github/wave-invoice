import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_business
from app.core.bill_payment_calc import delete_bill_payment, record_bill_payment
from app.db.session import get_db
from app.models.bill import Bill
from app.models.bill_payment import BillPayment
from app.models.business import Business
from app.schemas.bill_payment import BillPaymentCreate, BillPaymentOut

router = APIRouter(prefix="/api/businesses/{business_id}/bills/{bill_id}/payments", tags=["bill-payments"])


def _get_bill_or_404(db: Session, business_id: uuid.UUID, bill_id: uuid.UUID) -> Bill:
    bill = db.query(Bill).filter(Bill.id == bill_id, Bill.business_id == business_id).first()
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    return bill


def _get_payment_or_404(db: Session, bill_id: uuid.UUID, payment_id: uuid.UUID) -> BillPayment:
    payment = db.query(BillPayment).filter(BillPayment.id == payment_id, BillPayment.bill_id == bill_id).first()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment


@router.post("", response_model=BillPaymentOut, status_code=201)
def create_bill_payment(
    bill_id: uuid.UUID,
    payload: BillPaymentCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> BillPayment:
    bill = _get_bill_or_404(db, business.id, bill_id)
    try:
        payment = record_bill_payment(
            db, bill,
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


@router.get("", response_model=list[BillPaymentOut])
def list_bill_payments(
    bill_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> list[BillPayment]:
    _get_bill_or_404(db, business.id, bill_id)
    return (
        db.query(BillPayment)
        .filter(BillPayment.bill_id == bill_id)
        .order_by(BillPayment.payment_date.desc(), BillPayment.created_at.desc())
        .all()
    )


@router.delete("/{payment_id}", status_code=204)
def void_bill_payment(
    bill_id: uuid.UUID,
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    business: Business = Depends(get_current_business),
) -> None:
    bill = _get_bill_or_404(db, business.id, bill_id)
    payment = _get_payment_or_404(db, bill_id, payment_id)
    delete_bill_payment(db, bill, payment)
    db.commit()