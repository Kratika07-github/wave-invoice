import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class RecurringFrequency(str, enum.Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


class RecurringInvoiceStatus(str, enum.Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class RecurringInvoice(Base):
    """A schedule/template that generates real Invoice rows over time —
    e.g. 'bill ABC Technologies ₹50,000/month for AI Consulting'. Generation
    itself happens via generate_due_invoices() in recurring_calc.py, called
    either on demand (/run-due) or by a scheduler once one exists (Phase 8).
    """

    __tablename__ = "recurring_invoices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False
    )

    frequency: Mapped[RecurringFrequency] = mapped_column(
        SAEnum(RecurringFrequency, name="recurring_frequency"), nullable=False
    )
    status: Mapped[RecurringInvoiceStatus] = mapped_column(
        SAEnum(RecurringInvoiceStatus, name="recurring_invoice_status"),
        nullable=False,
        default=RecurringInvoiceStatus.ACTIVE,
    )

    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The next date an invoice should be generated for this schedule.
    # Starts equal to start_date; advances by `frequency` each time
    # generate_due_invoices() fires for this template.
    next_run_date: Mapped[date] = mapped_column(Date, nullable=False)

    due_days: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )

    line_items: Mapped[list["RecurringInvoiceLineItem"]] = relationship(
        back_populates="recurring_invoice",
        cascade="all, delete-orphan",
        order_by="RecurringInvoiceLineItem.sort_order",
    )


class RecurringInvoiceLineItem(Base):
    __tablename__ = "recurring_invoice_line_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recurring_invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_invoices.id"), nullable=False, index=True
    )
    product_service_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products_services.id"), nullable=True
    )

    description: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=1)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(default=0)

    recurring_invoice: Mapped["RecurringInvoice"] = relationship(back_populates="line_items")