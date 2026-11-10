import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ReminderRule(Base):
    """A configurable rule: 'send a reminder N days relative to due_date'.
    offset_days: negative = before due date, 0 = on due date, positive =
    after (overdue follow-up). E.g. -3, 0, 3, 7 covers Wave's typical
    before/on/after schedule; businesses can add/remove rules freely.
    """

    __tablename__ = "reminder_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    offset_days: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ReminderLog(Base):
    """One row per (invoice, rule) reminder actually sent — the guard
    against sending the same reminder twice. Checked by
    reminder_calc.get_due_reminders() before a new row is added here.
    """

    __tablename__ = "reminder_logs"
    __table_args__ = (UniqueConstraint("invoice_id", "reminder_rule_id", name="uq_reminder_log_invoice_rule"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=False)
    reminder_rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reminder_rules.id"), nullable=False
    )
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    # sent = emailed; skipped = a later reminder went the same day, or it came before reminders were switched on
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="sent", server_default="sent")