import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class EmailIntake(Base):
    """Timesheets by email for one business: the switch, who may send, and
    how far the mailbox (IMAP_* in .env) has been read."""

    __tablename__ = "email_intakes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # "name@company.com" or "@company.com" (anyone at that domain)
    allowed_senders: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Also take MSA / SOW / PO attachments (filed on the Documents page)
    include_documents: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # No longer used: mailboxes are in email_mailboxes now (moved there by the
    # phase18 migration). Kept so older databases still load.
    imap_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    imap_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    imap_user: Mapped[str | None] = mapped_column(String(320), nullable=True)
    imap_password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    imap_folder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How often the mailbox is checked, in minutes (empty = 3, or IMAP_POLL_MINUTES)
    poll_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Mailbox position: which folder and UIDs were read (UIDs restart when UIDVALIDITY changes)
    mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class EmailMessage(Base):
    """One email read from the mailbox, and what happened to each attachment."""

    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("business_id", "message_id", name="uq_email_messages_business_message"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id: Mapped[str] = mapped_column(String(500), nullable=False)
    sender: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mailbox: Mapped[str | None] = mapped_column(String(320), nullable=True)  # which mailbox it came to
    # Where it is in that mailbox, to fetch a file again ("Take this file")
    source_mailbox: Mapped[str | None] = mapped_column(String(64), nullable=True)  # EmailMailbox id, or "env"
    uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # taken (some file taken) | not_taken (files didn't look like timesheets) | no_files | ignored | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # [{filename, result: "taken" | "skipped", reason, doc_id, sha256}]
    files: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class EmailMailbox(Base):
    """A mailbox connected on Bill from Timesheets (a business can have several).
    The app password is stored encrypted (core/secret_box.py), never sent back."""

    __tablename__ = "email_mailboxes"
    __table_args__ = (UniqueConstraint("business_id", "address", name="uq_email_mailboxes_business_address"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    address: Mapped[str] = mapped_column(String(320), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=993)
    password_enc: Mapped[str] = mapped_column(Text, nullable=False)
    folder: Mapped[str] = mapped_column(String(255), nullable=False, default="Timesheets")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # How far it has been read (same meaning as on EmailIntake for the .env mailbox)
    mailbox: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
