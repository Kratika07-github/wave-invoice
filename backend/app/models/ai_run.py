import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class AiRun(Base):
    """One pass of "AI billing": which invoices it created from timesheets,
    which timesheets need the user, and which were skipped (already billed)."""

    __tablename__ = "ai_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)  # switched_on | new_timesheet | run_now
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")  # running | done | failed
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # [{invoice_id, number, customer, title, total, currency, review_count}]
    created: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # [{doc_id, filename, customer, code, reason}]  code: no_customer | not_approved | too_old |
    #   maybe_billed | no_rate | not_created
    attention: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # [{doc_id, filename, customer, reason}]  already invoiced, nothing to do
    skipped: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
