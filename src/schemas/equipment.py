"""Схемы расширения «оборудование» — в том же стиле, что и ядро."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from src.domain.enums import EquipmentCode


class AssignEquipmentRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    equipment: EquipmentCode


class EquipmentAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_id: int
    equipment: EquipmentCode
    created_at: datetime


class EquipmentListResponse(BaseModel):
    resource_id: int
    equipment: list[EquipmentAssignmentResponse]


class RequiredEquipmentResponse(BaseModel):
    booking_id: int
    required_equipment: list[EquipmentCode]
