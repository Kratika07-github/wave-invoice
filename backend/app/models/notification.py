import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class NotificationEvent(str, enum.Enum):
    INVOICE_VIEWED = "invoice_viewed"
    INVOICE_PAID = "invoice_paid"
    INVOICE_PARTIALLY_PAID = "invoice_partially_paid"
    INVOICE_OVERDUE = "invoice_overdue"
    REMINDER_SENT = "reminder_sent"
    # Added with the notification bell (Nov 2026)
    AI_INVOICE_READY = "ai_invoice_ready"  # AI billing made / updated an invoice, waiting for approval
    AI_NEEDS_YOU = "ai_needs_you"  # AI billing couldn't bill a timesheet
    AI_BILLING_FAILED = "ai_billing_failed"
    TIMESHEET_RECEIVED = "timesheet_received"  # came in by email and was read
    TIMESHEET_NEEDS_INPUT = "timesheet_needs_input"  # no customer matched: pick one
    TIMESHEETS_MISSING = "timesheets_missing"  # daily check, after the 5th
    EMAIL_FILE_NOT_TAKEN = "email_file_not_taken"  # looked like a timesheet but wasn't taken
    MAILBOX_ERROR = "mailbox_error"
    INVOICE_APPROVED = "invoice_approved"
    INVOICE_REJECTED = "invoice_rejected"
    INVOICE_SENT = "invoice_sent"
    INVOICE_CANCELLED = "invoice_cancelled"  # old notifications only
    INVOICE_VOIDED = "invoice_voided"
    INVOICE_DUE_SOON = "invoice_due_soon"  # daily check: due in 3 days
    INVOICE_EMAILED = "invoice_emailed"
    INVOICE_EMAIL_FAILED = "invoice_email_failed"
    CONTRACT_EXPIRING = "contract_expiring"  # daily check: PO / SOW / MSA / assignment ends in 30 days


class Notification(Base):
    """Append-only feed of invoice-related events. Phase 5 stub: no actual
    email/push delivery, just a queryable log — real delivery channels
    (WhatsApp/email) get wired in with the India module later.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ux_notifications_business_key", "business_id", "key", unique=True, postgresql_where=text("key IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id"), nullable=True
    )
    # stored as text (not a Postgres enum), so new kinds need no database change
    event: Mapped[NotificationEvent] = mapped_column(
        SAEnum(NotificationEvent, name="notification_event", native_enum=False, length=40), nullable=False
    )
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    # where clicking it goes when it isn't about one invoice ("/sales/bill-from-timesheets")
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # one notification per thing: e.g. "due_soon:<invoice id>" is never made twice
    key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # timezone-aware: a naive UTC time is read in the database's own time zone (IST on a
    # Mac set to India) and a new notification looked "5h ago"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))