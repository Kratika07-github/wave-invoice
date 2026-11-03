import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

DocType = Literal["msa", "sow", "po", "timesheet", "rate_card", "other"]


class CustomerDocumentOut(BaseModel):
    """List/detail shape. The (possibly long) text is fetched separately."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_id: uuid.UUID | None = None
    doc_type: DocType
    status: str
    error: str | None = None
    original_filename: str
    content_type: str | None = None
    size_bytes: int
    page_count: int | None = None
    text_source: str | None = None
    extracted_at: datetime | None = None
    uploaded_at: datetime
    updated_at: datetime | None = None


class CustomerDocumentUpdate(BaseModel):
    doc_type: DocType


class CustomerDocumentText(BaseModel):
    id: uuid.UUID
    status: str
    text: str | None = None


class UploadRejection(BaseModel):
    filename: str
    reason: str


class UploadResult(BaseModel):
    uploaded: list[CustomerDocumentOut]
    rejected: list[UploadRejection]


class DocumentExtraction(BaseModel):
    """What AI pulled out of a document. `review_fields` are dotted paths
    (e.g. "resources.0.rate") whose confidence is below the threshold."""

    id: uuid.UUID
    status: str
    values: dict | None = None
    confidence: dict[str, float] = {}
    review_fields: list[str] = []
    model: str | None = None
    extracted_at: datetime | None = None


class FillRequest(BaseModel):
    """Which documents to fill from; None = every extracted document."""

    document_ids: list[uuid.UUID] | None = None
    # The invoice being edited, so refilling it doesn't warn about itself.
    invoice_id: uuid.UUID | None = None
