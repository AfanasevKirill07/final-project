"""Роутер расширения «оборудование»."""

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse, Response

from src.api.deps import get_current_user, get_equipment_service
from src.db.models import User
from src.domain.enums import EquipmentCode
from src.schemas.equipment import (
    AssignEquipmentRequest,
    EquipmentAssignmentResponse,
    EquipmentListResponse,
    RequiredEquipmentResponse,
)
from src.services.equipment_service import EquipmentService

router = APIRouter(tags=["equipment"])


@router.get("/resources/{resource_id}/equipment", response_model=EquipmentListResponse)
async def list_equipment(
    resource_id: int = Path(ge=1),
    service: EquipmentService = Depends(get_equipment_service),
    _current_user: User = Depends(get_current_user),
) -> EquipmentListResponse:
    assignments = await service.list_equipment(resource_id)
    return EquipmentListResponse(
        resource_id=resource_id,
        equipment=[EquipmentAssignmentResponse.model_validate(item) for item in assignments],
    )


@router.post("/resources/{resource_id}/equipment", status_code=201)
async def assign_equipment(
    payload: AssignEquipmentRequest,
    resource_id: int = Path(ge=1),
    service: EquipmentService = Depends(get_equipment_service),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    assignment = await service.assign_equipment(
        resource_id, payload.equipment.value, current_user.role
    )
    body = EquipmentAssignmentResponse.model_validate(assignment).model_dump(mode="json")
    location = f"/api/v1/resources/{resource_id}/equipment/{payload.equipment.value}"
    return JSONResponse(status_code=201, content=body, headers={"Location": location})


@router.delete("/resources/{resource_id}/equipment/{equipment}", status_code=204)
async def remove_equipment(
    equipment: EquipmentCode,
    resource_id: int = Path(ge=1),
    service: EquipmentService = Depends(get_equipment_service),
    current_user: User = Depends(get_current_user),
) -> Response:
    await service.remove_equipment(resource_id, equipment.value, current_user.role)
    return Response(status_code=204)


@router.get(
    "/bookings/{booking_id}/required-equipment",
    response_model=RequiredEquipmentResponse,
)
async def booking_required_equipment(
    booking_id: int = Path(ge=1),
    service: EquipmentService = Depends(get_equipment_service),
    current_user: User = Depends(get_current_user),
) -> RequiredEquipmentResponse:
    codes = await service.booking_required_equipment(booking_id, current_user.id, current_user.role)
    return RequiredEquipmentResponse(
        booking_id=booking_id,
        required_equipment=[EquipmentCode(code) for code in codes],
    )
