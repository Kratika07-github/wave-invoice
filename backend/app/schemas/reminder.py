import uuid

from pydantic import BaseModel


class ReminderRuleCreate(BaseModel):
    offset_days: int
    label: str | None = None
    enabled: bool = True


class ReminderRuleUpdate(BaseModel):
    offset_days: int | None = None
    label: str | None = None
    enabled: bool | None = None


class ReminderRuleOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    offset_days: int
    label: str | None = None
    enabled: bool

    class Config:
        from_attributes = True


class ReminderRunResultOut(BaseModel):
    reminders_sent: int
    invoices_marked_overdue: int