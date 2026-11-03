import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.bill import BillStatus


class BillLineItemCreate(BaseModel):
    description: str
    quantity: Decimal = Decimal("1")
    unit_price: Decimal = Decimal("0")


class BillLineItemOut(BaseModel):
    id: uuid.UUID
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal

    class Config:
        from_attributes = True


class BillCreate(BaseModel):
    vendor_id: uuid.UUID
    issue_date: date | None = None
    due_date: date
    discount_amount: Decimal = Decimal("0")
    notes: str | None = None
    line_items: list[BillLineItemCreate] = Field(default_factory=list)


class BillUpdate(BaseModel):
    """Only allowed while status is DRAFT — enforced in the route."""

    vendor_id: uuid.UUID | None = None
    issue_date: date | None = None
    due_date: date | None = None
    discount_amount: Decimal | None = None
    notes: str | None = None
    line_items: list[BillLineItemCreate] | None = None


class BillStatusUpdate(BaseModel):
    status: BillStatus


class BillOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    vendor_id: uuid.UUID
    bill_number: str
    status: BillStatus
    issue_date: date
    due_date: date
    subtotal: Decimal
    discount_amount: Decimal
    total: Decimal
    amount_paid: Decimal
    amount_due: Decimal
    notes: str | None = None
    line_items: list[BillLineItemOut] = []

    class Config:
        from_attributes = True