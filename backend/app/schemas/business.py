import uuid

from pydantic import BaseModel, ConfigDict, Field, computed_field


class BusinessCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")


class BusinessUpdate(BaseModel):
    """"Edit business info" on the invoice editor."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class BusinessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    address: str | None = None
    email: str | None = None
    phone: str | None = None
    currency: str = "INR"
    logo_url: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def has_logo(self) -> bool:
        return bool(self.logo_url)
