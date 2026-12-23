"""Роутер переговорок."""

from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from src.api.deps import get_current_user, get_resource_service
from src.db.models import User
from src.domain.enums import EquipmentCode
from src.schemas.common import make_pagination
from src.schemas.resources import (
    AvailabilityResponse,
    AvailabilitySlot,
    CreateResourceRequest,
    ResourceListResponse,
    ResourceResponse,
)
from src.services.resource_service import ResourceService

router = APIRouter(tags=["resources"])


@router.get("/resources", response_model=ResourceListResponse)
async def list_resources(
    limit: int = Query(default=20, ge=1),
    offset: int = Query(default=0, ge=0),
    is_active: bool | None = Query(default=None),
    equipment: EquipmentCode | None = Query(default=None),
    service: ResourceService = Depends(get_resource_service),
    _current_user: User = Depends(get_current_user),
) -> ResourceListResponse:
    items, total, effective_limit = await service.list_resources(
        is_active=is_active,
        equipment=equipment.value if equipment is not None else None,
        limit=limit,
        offset=offset,
    )
    return ResourceListResponse(
        data=[ResourceResponse.model_validate(item) for item in items],
        pagination=make_pagination(total, effective_limit, offset, len(items)),
    )


@router.post("/resources", status_code=201)
async def create_resource(
    payload: CreateResourceRequest,
    service: ResourceService = Depends(get_resource_service),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    created = await service.create_resource(payload, current_user.role)
    body = ResourceResponse.model_validate(created).model_dump(mode="json")
    return JSONResponse(
        status_code=201,
        content=body,
        headers={"Location": f"/api/v1/resources/{created.id}"},
    )


@router.get("/resources/{resource_id}", response_model=ResourceResponse)
async def get_resource(
    resource_id: int = Path(ge=1),
    service: ResourceService = Depends(get_resource_service),
    _current_user: User = Depends(get_current_user),
) -> ResourceResponse:
    resource = await service.get_resource(resource_id)
    return ResourceResponse.model_validate(resource)


@router.get("/resources/{resource_id}/availability", response_model=AvailabilityResponse)
async def get_availability(
    resource_id: int = Path(ge=1),
    date: date = Query(...),
    service: ResourceService = Depends(get_resource_service),
    _current_user: User = Depends(get_current_user),
) -> AvailabilityResponse:
    free = await service.availability(resource_id, date)
    return AvailabilityResponse(
        resource_id=resource_id,
        date=date,
        slots=[AvailabilitySlot(starts_at=start, ends_at=end) for start, end in free],
    )
