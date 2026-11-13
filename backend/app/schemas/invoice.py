import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.invoice import InvoiceStatus

PAYMENT_TERMS = ("on_receipt", "net_15", "net_30", "net_45", "net_60", "net_90", "custom")
PaymentTerms = Literal["on_receipt", "net_15", "net_30", "net_45", "net_60", "net_90", "custom"]
DiscountType = Literal["amount", "percent"]


# --------------------------------------------------------------------------
# Column settings ("Edit columns" on the invoice editor)
# --------------------------------------------------------------------------


class ColumnSettings(BaseModel):
    """Labels and visibility of the line-item columns, as in Wave's
    "Edit columns" dialog. Stored per invoice."""

    items_label: str = Field(default="Items", max_length=40)
    units_label: str = Field(default="Quantity", max_length=40)
    price_label: str = Field(default="Price", max_length=40)
    amount_label: str = Field(default="Amount", max_length=40)
    hide_item_name: bool = False
    hide_item_description: bool = False
    hide_units: bool = False
    hide_price: bool = False
    hide_amount: bool = False


# --------------------------------------------------------------------------
# Line items
# --------------------------------------------------------------------------


class InvoiceLineItemCreate(BaseModel):
    product_service_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=255)
    description: str = ""
    quantity: Decimal = Field(default=Decimal("1"), ge=0)
    unit_price: Decimal = Field(default=Decimal("0"), ge=0)
    unit: Literal["hour", "day", "week", "month", "fixed"] | None = None
    tax_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _needs_name_or_description(self):
        if not (self.name or "").strip() and not self.description.strip():
            raise ValueError("Each item needs a name or a description")
        return self


class InvoiceLineItemTaxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sales_tax_id: uuid.UUID | None = None
    name: str
    abbreviation: str
    rate: Decimal
    amount: Decimal


class InvoiceLineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_service_id: uuid.UUID | None = None
    name: str | None = None
    description: str
    quantity: Decimal
    unit_price: Decimal
    unit: str | None = None
    line_total: Decimal
    taxes: list[InvoiceLineItemTaxOut] = []


class TaxBreakdownOut(BaseModel):
    sales_tax_id: uuid.UUID | None = None
    name: str
    abbreviation: str
    rate: Decimal
    tax_number: str | None = None
    amount: Decimal


# --------------------------------------------------------------------------
# Invoice create / update
# --------------------------------------------------------------------------


class _InvoiceFields(BaseModel):
    invoice_number: str | None = Field(default=None, max_length=50)
    po_number: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=100)
    summary: str | None = Field(default=None, max_length=255)
    payment_terms: PaymentTerms | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    exchange_rate: Decimal | None = Field(default=None, gt=0)
    discount_type: DiscountType | None = None
    discount_value: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None
    footer: str | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    column_settings: ColumnSettings | None = None
    # Set by the "From documents" tab; see Invoice.review_fields / fill_source.
    review_fields: list[str] | None = Field(default=None, max_length=300)
    fill_source: dict | None = None

    @field_validator("invoice_number")
    @classmethod
    def _strip_number(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("Invoice number can't be blank")
        return v

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        seen, out = set(), []
        for tag in v:
            t = tag.strip()[:40]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
        return out

    @model_validator(mode="after")
    def _check_discount(self):
        if self.discount_type == "percent" and self.discount_value is not None and self.discount_value > 100:
            raise ValueError("A percentage discount can't be more than 100%")
        return self


class InvoiceCreate(_InvoiceFields):
    customer_id: uuid.UUID
    issue_date: date | None = None
    due_date: date
    # Legacy fixed-amount discount (older clients). Ignored when discount_type is set.
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0)
    line_items: list[InvoiceLineItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_dates(self):
        if self.issue_date and self.due_date < self.issue_date:
            raise ValueError("Payment due date can't be before the invoice date")
        return self


class InvoiceUpdate(_InvoiceFields):
    """Allowed until the invoice is paid or cancelled (enforced in the route)."""

    customer_id: uuid.UUID | None = None
    issue_date: date | None = None
    due_date: date | None = None
    discount_amount: Decimal | None = Field(default=None, ge=0)
    line_items: list[InvoiceLineItemCreate] | None = Field(default=None, min_length=1)


class InvoiceStatusUpdate(BaseModel):
    status: InvoiceStatus


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_id: uuid.UUID
    customer_id: uuid.UUID
    invoice_number: str
    status: InvoiceStatus
    issue_date: date
    due_date: date
    title: str | None = None
    summary: str | None = None
    po_number: str | None = None
    payment_terms: str | None = None
    currency: str
    exchange_rate: Decimal
    subtotal: Decimal
    discount_type: str | None = None
    discount_value: Decimal
    discount_amount: Decimal
    tax_total: Decimal
    tax_breakdown: list[TaxBreakdownOut] = []
    total: Decimal
    amount_paid: Decimal
    amount_due: Decimal
    notes: str | None = None
    footer: str | None = None
    tags: list[str] = []
    column_settings: ColumnSettings | None = None
    review_fields: list[str] = []
    fill_source: dict | None = None
    line_items: list[InvoiceLineItemOut] = []
    created_at: datetime | None = None
    restored_at: datetime | None = None
    # set when the invoice was voided (it's then in the Archive, read-only)
    void_reason: str | None = None
    void_reason_label: str | None = None
    void_note: str | None = None
    voided_at: datetime | None = None
    voided_by: str | None = None

    @field_validator("column_settings", mode="before")
    @classmethod
    def _settings(cls, v):
        return v or None

    @field_validator("tags", "review_fields", mode="before")
    @classmethod
    def _tags(cls, v):
        return v or []


class InvoiceSummaryOut(BaseModel):
    """Numbers for the summary strip at the top of the Invoices page, in the
    business's home currency."""

    overdue: Decimal
    overdue_count: int
    due_next_30_days: Decimal
    due_next_30_days_count: int
    average_days_to_pay: int | None = None
    currency: str = "INR"


class NextNumberOut(BaseModel):
    invoice_number: str


class ArchivedInvoiceOut(BaseModel):
    """A deleted invoice waiting in the Archive."""
    id: uuid.UUID
    invoice_number: str
    status: InvoiceStatus
    customer_id: uuid.UUID
    customer_name: str
    issue_date: date
    total: Decimal
    currency: str
    deleted_at: datetime
    made_by_ai: bool = False
    void_reason: str | None = None
    void_reason_label: str | None = None
    void_note: str | None = None
    voided_at: datetime | None = None
    voided_by: str | None = None
