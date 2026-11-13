import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ActivityLog(Base):
    """Everything done in a business: who did what to which item, with the
    old -> new values. Written automatically when a change is committed
    (app/core/activity.py). Never edited or deleted from the app."""

    __tablename__ = "activity_log"
    __table_args__ = (Index("ix_activity_log_business_at", "business_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                         default=lambda: datetime.now(timezone.utc))
    # you (a signed-in person) | ai | mail | system
    actor: Mapped[str] = mapped_column(String(20), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # invoices | payments | customers | documents | estimates | products | purchases | ai | settings | account
    area: Mapped[str] = mapped_column(String(20), nullable=False)
    entity: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # what was done, without who: "changed Rohan Verma's PO number on Northstar_PO.pdf"
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    # the item's name inside `title`, shown as a link
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # [[field, old, new], ...]
    changes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
