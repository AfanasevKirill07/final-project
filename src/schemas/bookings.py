"""Схемы броней.

``CreateBookingRequest`` не содержит id/user_id/status: все ``extra``-поля
игнорируются, их назначает сервер. Единственное добавление расширения —
опциональный ``required_equipment`` (см. DECISIONS.md).
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from src.domain.enums import EquipmentCode
from src.schemas.common import Pagination


class CreateBookingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resource_id: int = Field(ge=1)
    starts_at: datetime
    ends_at: datetime
    comment: str | None = Field(default=None, max_length=500)
    required_equipment: list[EquipmentCode] = Field(default_factory=list)


class BookingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_id: int
    user_id: int
    starts_at: datetime
    ends_at: datetime
    status: str
    comment: str | None
    created_at: datetime
    calendar_data_stale: bool = False


class BookingListResponse(BaseModel):
    data: list[BookingResponse]
    pagination: Pagination
