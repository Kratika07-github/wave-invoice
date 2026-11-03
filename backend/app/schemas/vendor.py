import uuid

from pydantic import BaseModel, EmailStr


class VendorCreate(BaseModel):
    name: str
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None


class VendorUpdate(BaseModel):
    name: str | None = None
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None


class VendorOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    name: str
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    billing_address: str | None = None

    class Config:
        from_attributes = True