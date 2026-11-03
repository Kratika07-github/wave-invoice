import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.recurring_invoice import RecurringFrequency, RecurringInvoiceStatus


class RecurringInvoiceLineItemCreate(BaseModel):
    product_service_id: uuid.UUID | None = None
    description: str
    quantity: Decimal = Decimal("1")
    unit_price: Decimal = Decimal("0")


class RecurringInvoiceLineItemOut(BaseModel):
    id: uuid.UUID
    product_service_id: uuid.UUID | None = None
    description: str
    quantity: Decimal
    unit_price: Decimal

    class Config:
        from_attributes = True


class RecurringInvoiceCreate(BaseModel):
    customer_id: uuid.UUID
    frequency: RecurringFrequency
    start_date: date
    end_date: date | None = None
    due_days: int = 15
    discount_amount: Decimal = Decimal("0")
    notes: str | None = None
    line_items: list[RecurringInvoiceLineItemCreate] = Field(default_factory=list)


class RecurringInvoiceUpdate(BaseModel):
    customer_id: uuid.UUID | None = None
    frequency: RecurringFrequency | None = None
    end_date: date | None = None
    due_days: int | None = None
    discount_amount: Decimal | None = None
    notes: str | None = None
    line_items: list[RecurringInvoiceLineItemCreate] | None = None


class RecurringInvoiceStatusUpdate(BaseModel):
    status: RecurringInvoiceStatus


class RecurringInvoiceOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    customer_id: uuid.UUID
    frequency: RecurringFrequency
    status: RecurringInvoiceStatus
    start_date: date
    end_date: date | None = None
    next_run_date: date
    due_days: int
    discount_amount: Decimal
    notes: str | None = None
    line_items: list[RecurringInvoiceLineItemOut] = []

    class Config:
        from_attributes = True


class GenerateResultOut(BaseModel):
    """Returned by both /generate-now and /run-due so the caller can see
    exactly which invoices got created, not just a bare success flag."""

    generated_invoice_ids: list[uuid.UUID]
    count: int