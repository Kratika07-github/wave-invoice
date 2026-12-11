"""Team invites (Settings -> Team) and the platform log (/admin)."""
import uuid
from datetime import datetime, timedelta, timezone

from app.db.sa import DateTime, ForeignKey, String
from app.db.sa.dialects.postgresql import UUID
from app.db.sa.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.business import BusinessRole

INVITE_DAYS = 7


class BusinessInvite(Base):
    """Someone asked to join a business. Accepted from the invite link, or by
    itself when that email signs up (or already has an account)."""

    __tablename__ = "business_invites"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)  # lower case
    role: Mapped[BusinessRole] = mapped_column(default=BusinessRole.ACCOUNTANT)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlatformEvent(Base):
    """What the platform admin sees under System events: sign-ups, new
    businesses, blocked sign-ins, and every admin action. No business data."""

    __tablename__ = "platform_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True,
                                         default=lambda: datetime.now(timezone.utc))
    # signup | business | invite | signin_blocked | admin
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    business_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


def platform_event(db, kind: str, text: str, *, user_id=None, business_id=None) -> None:
    """Add a line to the platform log (saved with the caller's commit)."""
    db.add(PlatformEvent(kind=kind, text=text[:500], user_id=user_id, business_id=business_id))
