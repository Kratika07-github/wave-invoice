import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr


class CustomerCreate(BaseModel):
    name: str
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None


class CustomerUpdate(BaseModel):
    name: str | None = None
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None
    invoice_columns: dict | None = None


class CustomerOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    name: str
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None
    invoice_columns: dict | None = None
    archived_at: datetime | None = None

    class Config:
        from_attributes = True