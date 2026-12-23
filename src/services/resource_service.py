"""Переговорки: создание (только admin), список, доступность."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from src.db.models import Resource
from src.db.unit_of_work import UnitOfWork
from src.domain.enums import UserRole
from src.domain.exceptions import ForbiddenError, NotFoundError
from src.schemas.resources import CreateResourceRequest

_MAX_LIMIT = 100
# Компания в Москве; у московского времени нет сезонных переходов,
# поэтому фиксированный сдвиг +03:00 корректен для дат продакшена.
MSK = timezone(timedelta(hours=3), "Europe/Moscow")


class ResourceService:
    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def list_resources(
        self,
        *,
        is_active: bool | None,
        equipment: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Resource], int, int]:
        effective_limit = max(1, min(limit, _MAX_LIMIT))
        async with UnitOfWork(self._session_factory) as uow:
            items, total = await uow.resources.list_resources(
                is_active=is_active,
                equipment=equipment,
                limit=effective_limit,
                offset=offset,
            )
            return items, total, effective_limit

    async def create_resource(self, payload: CreateResourceRequest, actor_role: str) -> Resource:
        if actor_role != UserRole.ADMIN.value:
            raise ForbiddenError("Создавать переговорки может только администратор")
        async with UnitOfWork(self._session_factory) as uow:
            resource = Resource(
                name=payload.name,
                capacity=payload.capacity,
                is_active=payload.is_active,
            )
            created = await uow.resources.create(resource)
            await uow.commit()
            return created

    async def get_resource(self, resource_id: int) -> Resource:
        async with UnitOfWork(self._session_factory) as uow:
            resource = await uow.resources.get_by_id(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            return resource

    async def availability(self, resource_id: int, day: date) -> list[tuple[datetime, datetime]]:
        async with UnitOfWork(self._session_factory) as uow:
            resource = await uow.resources.get_by_id(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            day_start = datetime.combine(day, time.min, tzinfo=MSK)
            day_end = day_start + timedelta(days=1)
            busy_bookings = await uow.bookings.list_for_resource_between(
                resource_id, day_start, day_end
            )

        busy: list[tuple[datetime, datetime]] = []
        for booking in busy_bookings:
            start = max(booking.starts_at, day_start)
            end = min(booking.ends_at, day_end)
            if start < end:
                busy.append((start, end))
        busy.sort(key=lambda interval: interval[0])

        merged: list[tuple[datetime, datetime]] = []
        for start, end in busy:
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))

        free: list[tuple[datetime, datetime]] = []
        cursor = day_start
        for start, end in merged:
            if cursor < start:
                free.append((cursor, start))
            cursor = max(cursor, end)
        if cursor < day_end:
            free.append((cursor, day_end))
        return free
