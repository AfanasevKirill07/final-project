"""Расширение «оборудование»: назначение, список, удаление, требования брони.

Конфликтные правила расширения (возвращают 409, как и ядро):
- повторное назначение того же оборудования той же переговорке;
- удаление оборудования, которое требуют будущие активные брони;
- создание брони с требованием оборудования, которого у переговорки нет
  (проверяется в booking_service, здесь — хранение требований).
"""

from __future__ import annotations

from datetime import UTC, datetime

from src.db.models import ResourceEquipment
from src.db.unit_of_work import UnitOfWork
from src.domain.enums import UserRole
from src.domain.exceptions import ConflictError, ForbiddenError, NotFoundError


class EquipmentService:
    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def list_equipment(self, resource_id: int) -> list[ResourceEquipment]:
        async with UnitOfWork(self._session_factory) as uow:
            resource = await uow.resources.get_by_id(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            return await uow.equipment.list_for_resource(resource_id)

    async def assign_equipment(
        self, resource_id: int, equipment: str, actor_role: str
    ) -> ResourceEquipment:
        if actor_role != UserRole.ADMIN.value:
            raise ForbiddenError("Назначать оборудование может только администратор")
        async with UnitOfWork(self._session_factory) as uow:
            resource = await uow.resources.get_by_id(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            existing = await uow.equipment.get_assignment(resource_id, equipment)
            if existing is not None:
                raise ConflictError(
                    "Это оборудование уже назначено переговорке",
                    code="EQUIPMENT_ALREADY_ASSIGNED",
                )
            assignment = await uow.equipment.assign(resource_id, equipment)
            await uow.commit()
            return assignment

    async def remove_equipment(self, resource_id: int, equipment: str, actor_role: str) -> None:
        if actor_role != UserRole.ADMIN.value:
            raise ForbiddenError("Удалять оборудование может только администратор")
        now = datetime.now(UTC)
        async with UnitOfWork(self._session_factory) as uow:
            resource = await uow.resources.get_by_id(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            assignment = await uow.equipment.get_assignment(resource_id, equipment)
            if assignment is None:
                raise NotFoundError("Оборудование не назначено этой переговорке")
            in_use = await uow.equipment.is_required_by_future_booking(resource_id, equipment, now)
            if in_use:
                raise ConflictError(
                    "Оборудование требуют будущие активные брони этой переговорки",
                    code="EQUIPMENT_IN_USE",
                )
            await uow.equipment.delete_assignment(assignment)
            await uow.commit()

    async def booking_required_equipment(
        self, booking_id: int, actor_user_id: int, actor_role: str
    ) -> list[str]:
        async with UnitOfWork(self._session_factory) as uow:
            booking = await uow.bookings.get_by_id(booking_id)
            if booking is None:
                raise NotFoundError("Бронь не найдена")
            if booking.user_id != actor_user_id and actor_role != UserRole.ADMIN.value:
                raise ForbiddenError("Бронь принадлежит другому пользователю")
            return await uow.equipment.list_codes_for_booking(booking_id)
