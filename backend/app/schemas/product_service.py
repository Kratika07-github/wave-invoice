import uuid
from decimal import Decimal

from pydantic import BaseModel


class ProductServiceCreate(BaseModel):
    name: str
    description: str | None = None
    default_price: Decimal = Decimal("0")
    income_category: str | None = None


class ProductServiceUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    default_price: Decimal | None = None
    income_category: str | None = None


class ProductServiceOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    name: str
    description: str | None = None
    default_price: Decimal
    income_category: str | None = None

    class Config:
        from_attributes = True