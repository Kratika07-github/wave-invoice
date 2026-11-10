"""Things the in-app assistant was asked to DO (Phase 3 of the chatbot).

Every action is shown first as a preview with Confirm / Cancel: the preview is
stored here as "pending", and only a Confirm by someone signed in to the same
business runs it (once). The row then keeps who confirmed it, when, and what
happened, so there is always a record of what was done from chat.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# pending -> running -> done | failed; or pending -> cancelled | expired
ACTION_STATUSES = ("pending", "running", "done", "failed", "cancelled", "expired")


class AssistantAction(Base):
    __tablename__ = "assistant_action_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)  # approve | reject | payment | restore | check_mail
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # what exactly will be done
    summary: Mapped[str] = mapped_column(String(500), nullable=False)  # the preview line, e.g. "Approve INV-0012 (₹4,000.00)"
    question: Mapped[str | None] = mapped_column(String(500), nullable=True)  # what was typed, if anything
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    result: Mapped[str | None] = mapped_column(String(1000), nullable=True)  # what happened / why it failed
    # timezone-aware: a naive UTC time would be read in the database's own time zone
    # (e.g. IST), and a fresh preview would look hours old
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[str | None] = mapped_column(String(255), nullable=True)  # email of who confirmed / cancelled
