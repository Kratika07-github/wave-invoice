import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.estimate import EstimateStatus

# Estimates share the invoice editor, so they share its line/tax/column shapes.
from app.schemas.invoice import (
    ColumnSettings,
    DiscountType,
    InvoiceLineItemCreate as EstimateLineItemCreate,
    InvoiceLineItemOut as EstimateLineItemOut,
    TaxBreakdownOut,
)

__all__ = [
    "EstimateCreate",
    "EstimateLineItemCreate",
    "EstimateLineItemOut",
    "EstimateOut",
    "EstimateStatusUpdate",
    "EstimateUpdate",
]

ValidityTerms = Literal["net_15", "net_30", "net_45", "net_60", "net_90", "custom"]


class _EstimateFields(BaseModel):
    estimate_number: str | None = Field(default=None, max_length=50)
    customer_ref: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=100)
    summary: str | None = Field(default=None, max_length=255)
    validity_terms: ValidityTerms | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    exchange_rate: Decimal | None = Field(default=None, gt=0)
    discount_type: DiscountType | None = None
    discount_value: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None
    footer: str | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    column_settings: ColumnSettings | None = None

    @field_validator("estimate_number")
    @classmethod
    def _strip_number(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("Estimate number can't be blank")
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


class EstimateCreate(_EstimateFields):
    customer_id: uuid.UUID
    issue_date: date | None = None
    expiry_date: date | None = None  # "Valid until"; defaults to 30 days after the date
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0)  # legacy fixed discount
    line_items: list[EstimateLineItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_dates(self):
        if self.issue_date and self.expiry_date and self.expiry_date < self.issue_date:
            raise ValueError("Valid until can't be before the estimate date")
        return self


class EstimateUpdate(_EstimateFields):
    """Allowed until the estimate has been converted to an invoice."""

    customer_id: uuid.UUID | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    discount_amount: Decimal | None = Field(default=None, ge=0)
    line_items: list[EstimateLineItemCreate] | None = Field(default=None, min_length=1)


class EstimateStatusUpdate(BaseModel):
    status: EstimateStatus


class EstimateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_id: uuid.UUID
    customer_id: uuid.UUID
    converted_invoice_id: uuid.UUID | None = None
    estimate_number: str
    status: EstimateStatus
    issue_date: date
    expiry_date: date | None = None
    title: str | None = None
    summary: str | None = None
    customer_ref: str | None = None
    validity_terms: str | None = None
    currency: str
    exchange_rate: Decimal
    subtotal: Decimal
    discount_type: str | None = None
    discount_value: Decimal
    discount_amount: Decimal
    tax_total: Decimal
    tax_breakdown: list[TaxBreakdownOut] = []
    total: Decimal
    notes: str | None = None
    footer: str | None = None
    tags: list[str] = []
    column_settings: ColumnSettings | None = None
    line_items: list[EstimateLineItemOut] = []
    created_at: datetime | None = None

    @field_validator("column_settings", mode="before")
    @classmethod
    def _settings(cls, v):
        return v or None

    @field_validator("tags", mode="before")
    @classmethod
    def _tags(cls, v):
        return v or []


class EstimateNextNumberOut(BaseModel):
    estimate_number: str
