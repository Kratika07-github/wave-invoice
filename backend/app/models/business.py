import uuid
from datetime import date, datetime, timezone
from enum import Enum

from app.db.sa import Boolean, Date, DateTime, ForeignKey, String, false
from app.db.sa.dialects.postgresql import JSONB, UUID
from app.db.sa.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class BusinessRole(str, Enum):
    """What a person may do in a business (Settings -> Team):
    owner: everything; there is one, and nobody can remove or change them.
    admin: everything, including the team, except touching the owner.
    accountant: invoices, customers, payments, documents, AI billing; not the team.
    viewer: can look at everything, can't change anything.
    employee: older name, treated like accountant."""

    OWNER = "owner"
    ADMIN = "admin"
    ACCOUNTANT = "accountant"
    VIEWER = "viewer"
    EMPLOYEE = "employee"


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    logo_url: Mapped[str] = mapped_column(String(500), nullable=True)
    address: Mapped[str] = mapped_column(String(500), nullable=True)
    email: Mapped[str] = mapped_column(String(255), nullable=True)
    phone: Mapped[str] = mapped_column(String(50), nullable=True)
    # Tax number printed under the business details on invoices (when set)
    gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    country: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Paused by the platform admin: nobody can open it until restored
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Home currency — reports and dashboards are shown in this (Phase 7).
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    # Other names the business trades under. The Documents page never files a
    # document under a customer with one of these names (it's the vendor: us).
    other_names: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # "AI billing" switch: turn timesheets into invoices awaiting approval.
    ai_billing_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    # the day the daily notification checks (due soon, overdue, contracts, timesheets) last ran
    notifications_checked_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # the mailbox invoices are emailed from (an email_mailboxes id, or "env"); remembered from the last send
    invoice_email_from: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Payment reminders: emailed by themselves from a connected mailbox (see core/payment_reminders.py)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    reminders_from: Mapped[str | None] = mapped_column(String(64), nullable=True)  # mailbox id or "env"
    reminders_cc: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reminders_started_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # nothing older is sent
    reminders_last_run: Mapped[date | None] = mapped_column(Date, nullable=True)

    members: Mapped[list["BusinessMember"]] = relationship(back_populates="business")


class BusinessMember(Base):
    """Join table: which users belong to which business, and with what role."""

    __tablename__ = "business_members"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False
    )
    role: Mapped[BusinessRole] = mapped_column(default=BusinessRole.OWNER)
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True,
                                                       default=lambda: datetime.now(timezone.utc))

    user: Mapped["User"] = relationship(back_populates="memberships")
    business: Mapped["Business"] = relationship(back_populates="members")
