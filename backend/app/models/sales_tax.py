import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class SalesTax(Base):
    """A tax the business charges on sales, e.g. 'GST 18%' or 'VAT 20%'.

    Line items store a snapshot of the name and rate they were taxed at
    (InvoiceLineItemTax), so changing a rate later never rewrites old
    invoices. Taxes that are already in use get archived, not deleted.
    """

    __tablename__ = "sales_taxes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    abbreviation: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tax_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    show_tax_number: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)  # percent, e.g. 18.0000
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
