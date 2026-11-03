import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class SalesTaxCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    abbreviation: str = Field(min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=255)
    tax_number: str | None = Field(default=None, max_length=50)
    show_tax_number: bool = False
    rate: Decimal = Field(ge=0, le=100)


class SalesTaxUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    abbreviation: str | None = Field(default=None, min_length=1, max_length=20)
    description: str | None = Field(default=None, max_length=255)
    tax_number: str | None = Field(default=None, max_length=50)
    show_tax_number: bool | None = None
    rate: Decimal | None = Field(default=None, ge=0, le=100)
    archived: bool | None = None


class SalesTaxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    abbreviation: str
    description: str | None = None
    tax_number: str | None = None
    show_tax_number: bool
    rate: Decimal
    archived: bool
