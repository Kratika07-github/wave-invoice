import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# What kind of paper this is. Drives which fields get extracted (phase 2).
DOC_TYPES = ("msa", "sow", "po", "timesheet", "rate_card", "other")

# Lifecycle:
#   processing  -> file saved, text being read
#   text_ready  -> text read, ready for AI extraction
#   scanned     -> no text layer (image / scanned PDF); read by the vision model if one is set
#   failed      -> couldn't read the file (see `error`)
#   extracting  -> AI is pulling out billing facts
#   extracted   -> done; see extracted_data / field_confidence
# A failed extraction goes back to text_ready with `error` set, so the text
# is kept and "Extract again" can retry.
DOC_STATUSES = ("processing", "text_ready", "scanned", "failed", "extracting", "extracted")


class CustomerDocument(Base):
    """A contract / PO / timesheet a customer gave us. Uploaded once, read
    once; invoices are later filled from what was extracted. Bytes live on disk
    under backend/uploads/customer-documents/ — see file_storage.py."""

    __tablename__ = "customer_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False, index=True
    )
    # Empty for a timesheet uploaded on "Bill from timesheets" until it's
    # matched to its customer.
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), nullable=True, index=True
    )

    doc_type: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="processing")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    # Plain text read from the file (PDF text, Word paragraphs, sheet rows).
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # "text" = read straight from the file; "ai_vision" = a scan read by the
    # vision model (a bit less trustworthy, so confidence is scaled down).
    text_source: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # AI extraction (see app/core/document_extract.py). extracted_data holds
    # plain values; field_confidence maps "resources.0.rate" -> 0..1.
    extracted_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    field_confidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    extraction_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # "inbox" = uploaded on the Documents page (filed under a customer
    # automatically); "email" = a timesheet fetched from the mailbox (shown on
    # Bill from Timesheets); None = customer's Documents tab / Bill from Timesheets.
    upload_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Documents page only: {"state": "assigned" | "new_customer" | "needs_input",
    # "reason", "suggestions": [customer ids], "new_customer": {...}, "bill_to"}
    assignment: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Billing details the user corrected (see app/core/document_edits.py);
    # re-applied whenever the document is read again.
    user_edits: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Where the file came from when it wasn't uploaded by hand:
    # {"via": "email", "from", "subject", "received_at"}
    source_detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )
