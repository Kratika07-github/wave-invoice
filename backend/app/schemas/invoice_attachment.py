import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AttachmentOut(BaseModel):
    """A file attached to an invoice or estimate."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    content_type: str | None = None
    size_bytes: int
    uploaded_at: datetime


InvoiceAttachmentOut = AttachmentOut  # backwards-compatible name
