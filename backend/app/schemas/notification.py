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

    class Config:
        from_attributes = True