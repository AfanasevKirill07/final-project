"""Зависимости FastAPI: фабрики сервисов, текущего пользователя, календаря.

Роутеры получают готовые сервисы и доменные объекты — сессии базы
и клиентов здесь, на инфраструктурном слое, а не в роутерах.
"""

from __future__ import annotations

from fastapi import Depends, Header, Request

from src.config import Settings
from src.db.models import User
from src.db.unit_of_work import UnitOfWork
from src.domain.exceptions import UnauthorizedError
from src.security import verify_access_token
from src.services.auth_service import AuthService
from src.services.booking_service import BookingService
from src.services.equipment_service import EquipmentService
from src.services.resource_service import ResourceService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_factory(request: Request):
    return request.app.state.session_factory


def get_calendar_client(request: Request):
    return getattr(request.app.state, "calendar_client", None)


def get_auth_service(
    session_factory=Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    return AuthService(session_factory, settings)


def get_resource_service(
    session_factory=Depends(get_session_factory),
) -> ResourceService:
    return ResourceService(session_factory)


def get_booking_service(
    session_factory=Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
    calendar_client=Depends(get_calendar_client),
) -> BookingService:
    return BookingService(session_factory, settings, calendar_client)


def get_equipment_service(
    session_factory=Depends(get_session_factory),
) -> EquipmentService:
    return EquipmentService(session_factory)


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    session_factory=Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> User:
    if authorization is None or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Требуется авторизация")
    token = authorization[len("Bearer ") :].strip()
    try:
        payload = verify_access_token(token, settings.auth_secret_key)
        user_id = int(payload.get("sub", ""))
    except (ValueError, TypeError):
        raise UnauthorizedError("Недействительный токен") from None

    async with UnitOfWork(session_factory) as uow:
        user = await uow.users.get_by_id(user_id)
        if user is None:
            raise UnauthorizedError("Недействительный токен")
        return user
