from pydantic import BaseModel, EmailStr, Field


class BaseDeliveryPartner(BaseModel):
    name: str
    email: EmailStr
    serviceable_zip_codes: list[int]
    max_handling_capacity: int


class DeliveryPartnerRead(BaseDeliveryPartner):
    active_shipment_count: int = 0


class DeliveryPartnerUpdate(BaseModel):
    email: EmailStr | None = Field(default=None)
    serviceable_zip_codes: list[int] | None = Field(default=None)
    max_handling_capacity: int | None = Field(default=None, ge=0)


class DeliveryPartnerCreate(BaseDeliveryPartner):
    password: str