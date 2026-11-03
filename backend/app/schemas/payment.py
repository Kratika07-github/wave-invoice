import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.models.payment import PaymentMethod


class PaymentCreate(BaseModel):
    amount: Decimal
    payment_date: date | None = None
    method: PaymentMethod
    reference: str | None = None
    notes: str | None = None


class PaymentOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    amount: Decimal
    payment_date: date
    method: PaymentMethod
    reference: str | None = None
    notes: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True