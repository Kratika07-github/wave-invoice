import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.notification import NotificationEvent


class NotificationOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID | None = None
    event: NotificationEvent
    message: str
    created_at: datetime
    link: str | None = None  # where it goes when it isn't about one invoice
    read_at: datetime | None = None

    class Config:
        from_attributes = True


class NotificationPage(BaseModel):
    """The bell and the Notifications page."""

    items: list[NotificationOut]
    unread: int
    total: int
