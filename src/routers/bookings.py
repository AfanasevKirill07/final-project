"""Роутер броней. Только перевод HTTP <-> сервис, никакой логики."""

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Path, Query
from fastapi.responses import JSONResponse

from src.api.deps import get_booking_service, get_current_user
from src.db.models import User
from src.domain.enums import BookingStatus
from src.schemas.bookings import (
    BookingListResponse,
    BookingResponse,
    CreateBookingRequest,
)
from src.schemas.common import make_pagination
from src.services.booking_service import BookingService

router = APIRouter(tags=["bookings"])


@router.get("/bookings", response_model=BookingListResponse)
async def list_bookings(
    limit: int = Query(default=20, ge=1),
    offset: int = Query(default=0, ge=0),
    resource_id: int | None = Query(default=None),
    status: BookingStatus | None = Query(default=None),
    time_from: datetime | None = Query(default=None, alias="from"),
    time_to: datetime | None = Query(default=None, alias="to"),
    sort: str = Query(default="starts_at"),
    service: BookingService = Depends(get_booking_service),
    current_user: User = Depends(get_current_user),
) -> BookingListResponse:
    items, total, effective_limit = await service.list_bookings(
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        resource_id=resource_id,
        booking_status=status.value if status is not None else None,
        time_from=time_from,
        time_to=time_to,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return BookingListResponse(
        data=[BookingResponse.model_validate(item) for item in items],
        pagination=make_pagination(total, effective_limit, offset, len(items)),
    )


@router.post("/bookings", status_code=201)
async def create_booking(
    payload: CreateBookingRequest,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    service: BookingService = Depends(get_booking_service),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    booking = await service.create_booking(payload, current_user.id, idempotency_key)
    body = BookingResponse.model_validate(booking).model_dump(mode="json")
    return JSONResponse(
        status_code=201,
        content=body,
        headers={"Location": f"/api/v1/bookings/{booking.id}"},
    )


@router.get("/bookings/{booking_id}", response_model=BookingResponse)
async def get_booking(
    booking_id: int = Path(ge=1),
    service: BookingService = Depends(get_booking_service),
    current_user: User = Depends(get_current_user),
) -> BookingResponse:
    booking = await service.get_booking(booking_id, current_user.id, current_user.role)
    return BookingResponse.model_validate(booking)


@router.post("/bookings/{booking_id}/confirm", response_model=BookingResponse)
async def confirm_booking(
    booking_id: int = Path(ge=1),
    service: BookingService = Depends(get_booking_service),
    current_user: User = Depends(get_current_user),
) -> BookingResponse:
    booking = await service.confirm_booking(booking_id, current_user.id)
    return BookingResponse.model_validate(booking)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingResponse)
async def cancel_booking(
    booking_id: int = Path(ge=1),
    service: BookingService = Depends(get_booking_service),
    current_user: User = Depends(get_current_user),
) -> BookingResponse:
    booking = await service.cancel_booking(booking_id, current_user.id)
    return BookingResponse.model_validate(booking)
