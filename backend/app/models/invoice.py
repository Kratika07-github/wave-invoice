import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, Text, false
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy import event
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship, with_loader_criteria

from app.db.session import Base
from app.models import sales_tax  # noqa: F401  (registers sales_taxes for the FK below)


class InvoiceStatus(str, enum.Enum):
    DRAFT = "draft"
    SENT = "sent"
    VIEWED = "viewed"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELLED = "cancelled"  # old: replaced by VOID (existing rows were moved to void)
    VOID = "void"  # a sent invoice taken back: kept in the Archive for the records, number never reused


# Why an invoice was voided (shown in the Archive and on the invoice).
VOID_REASONS = {
    "wrong_details": "Wrong amount or details",
    "duplicate": "Duplicate invoice",
    "customer_cancelled": "Customer cancelled the work",
    "other": "Other",
    "cancelled_before": "Cancelled before void was added",
    "deleted_before": "Deleted before void was added",
}


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )

    invoice_number: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        SAEnum(InvoiceStatus, name="invoice_status"), nullable=False, default=InvoiceStatus.DRAFT
    )

    issue_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)

    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)

    # Phase 5: running total of payments recorded against this invoice.
    # Kept in sync exclusively via app/core/payment_calc.py — never set
    # this directly from a route or anywhere else, or it will drift out
    # of sync with the actual Payment rows.
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)

    notes: Mapped[str] = mapped_column(Text, nullable=True)

    # Phase 7 — Wave-style invoice editor fields
    title: Mapped[str | None] = mapped_column(String(100), nullable=True)  # "Invoice", "Tax Invoice", ...
    summary: Mapped[str | None] = mapped_column(String(255), nullable=True)  # subheading / project name
    po_number: Mapped[str | None] = mapped_column(String(100), nullable=True)  # P.O./S.O. number
    payment_terms: Mapped[str | None] = mapped_column(String(20), nullable=True)  # on_receipt, net_15, ..., custom
    footer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ISO-4217 code of the invoice; exchange_rate converts 1 unit of it into
    # the business's home currency (1 when they're the same). Dashboards and
    # summaries multiply by this so mixed-currency totals still add up.
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=1)
    # How the discount was entered; discount_amount above is the resulting money value.
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)  # "amount" | "percent"
    discount_value: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    column_settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Filled from customer documents: which fields still say "Review it once"
    # (e.g. "reference", "lines.0.quantity"), and what was filled from where,
    # so a later "Refill" only touches fields the user hasn't changed.
    review_fields: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    fill_source: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )
    # Set when the invoice is deleted: it moves to the Archive (restorable)
    # and is hidden everywhere else until restored or deleted permanently.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When it was last brought back from the Archive (shown on the "Restored" tab).
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # payment reminders switched off for this invoice ("they said they'll pay next week")
    reminders_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # Void (a sent invoice taken back): why, a note, when and by whom. A void
    # invoice also has deleted_at set (it's in the Archive) but can't be
    # restored or deleted.
    void_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    void_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    line_items: Mapped[list["InvoiceLineItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLineItem.sort_order"
    )

    @property
    def void_reason_label(self) -> str | None:
        return VOID_REASONS.get(self.void_reason or "", self.void_reason) if self.void_reason else None

    @property
    def tax_breakdown(self) -> list[dict]:
        from app.api.document_helpers import tax_breakdown

        return tax_breakdown(self)

    @property
    def amount_due(self) -> Decimal:
        return (self.total - self.amount_paid).quantize(Decimal("0.01"))


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False, index=True
    )
    product_service_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products_services.id"), nullable=True
    )

    name: Mapped[str | None] = mapped_column(String(255), nullable=True)  # item name (Phase 7)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=1)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    # Billing unit of this line: hour / day / week / month / fixed (None = not set)
    unit: Mapped[str | None] = mapped_column(String(10), nullable=True)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(default=0)

    invoice: Mapped["Invoice"] = relationship(back_populates="line_items")
    taxes: Mapped[list["InvoiceLineItemTax"]] = relationship(
        back_populates="line_item", cascade="all, delete-orphan", lazy="selectin"
    )


class InvoiceLineItemTax(Base):
    """A tax applied to one line, with the name/rate copied at the time so
    later changes to the SalesTax never alter an issued invoice."""

    __tablename__ = "invoice_line_item_taxes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    line_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoice_line_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sales_tax_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_taxes.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    abbreviation: Mapped[str] = mapped_column(String(20), nullable=False)
    tax_number: Mapped[str | None] = mapped_column(String(50), nullable=True)  # only if shown on invoices
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)

    line_item: Mapped["InvoiceLineItem"] = relationship(back_populates="taxes")

# Archived invoices are invisible to every query (lists, totals, reports,
# reminders, "already invoiced" checks, AI billing...) unless a query asks
# for them with .execution_options(include_archived=True).
INCLUDE_ARCHIVED = {"include_archived": True}


@event.listens_for(Session, "do_orm_execute")
def _hide_archived_invoices(state) -> None:
    if (state.is_select and not state.is_column_load and not state.is_relationship_load
            and not state.execution_options.get("include_archived", False)):
        state.statement = state.statement.options(
            with_loader_criteria(Invoice, lambda cls: cls.deleted_at.is_(None), include_aliases=True)
        )
