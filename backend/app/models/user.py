import uuid
from datetime import datetime, timezone

from app.db.sa import DateTime, LargeBinary, String
from app.db.sa.dialects.postgresql import UUID
from app.db.sa.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # profile photo (top bar): a small square image kept in the database, so it survives
    # server restarts (Render's disk doesn't). Loaded only when the photo itself is asked for.
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    photo_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    photo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    memberships: Mapped[list["BusinessMember"]] = relationship(back_populates="user")

    @property
    def is_platform_admin(self) -> bool:
        """PLATFORM_ADMIN_EMAILS in .env (comma separated): who sees /admin."""
        from app.core.config import settings

        admins = {e.strip().lower() for e in (settings.platform_admin_emails or "").split(",") if e.strip()}
        return bool(self.email) and self.email.lower() in admins

    @property
    def has_photo(self) -> bool:
        return self.photo_updated_at is not None

    @property
    def photo_version(self) -> int | None:
        """Changes whenever the photo changes, so the app knows to load it again."""
        return int(self.photo_updated_at.timestamp()) if self.photo_updated_at else None
