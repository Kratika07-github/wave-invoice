import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class ReceiptUpdate(BaseModel):
    bill_id: uuid.UUID | None = None
    vendor_name: str | None = None
    amount: Decimal | None = None
    receipt_date: date | None = None
    notes: str | None = None


class ReceiptOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    bill_id: uuid.UUID | None = None
    original_filename: str
    content_type: str | None = None
    size_bytes: int
    vendor_name: str | None = None
    amount: Decimal | None = None
    receipt_date: date | None = None
    notes: str | None = None
    uploaded_at: datetime

    class Config:
        from_attributes = True