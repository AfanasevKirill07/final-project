"""Схемы переговорок и доступности."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.common import Pagination


class CreateResourceRequest(BaseModel):
    # extra="ignore": клиент не может назначить id/created_at и т.п.
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(ge=1, le=500)
    is_active: bool = True


class ResourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    capacity: int
    is_active: bool
    created_at: datetime


class ResourceListResponse(BaseModel):
    data: list[ResourceResponse]
    pagination: Pagination


class AvailabilitySlot(BaseModel):
    starts_at: datetime
    ends_at: datetime


class AvailabilityResponse(BaseModel):
    resource_id: int
    date: date
    slots: list[AvailabilitySlot]
