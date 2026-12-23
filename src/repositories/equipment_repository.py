"""Репозиторий расширения «оборудование»."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Booking, BookingRequiredEquipment, ResourceEquipment


class EquipmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def assign(self, resource_id: int, equipment: str) -> ResourceEquipment:
        assignment = ResourceEquipment(resource_id=resource_id, equipment=equipment)
        self._session.add(assignment)
        await self._session.flush()
        return assignment

    async def get_assignment(self, resource_id: int, equipment: str) -> ResourceEquipment | None:
        stmt = select(ResourceEquipment).where(
            ResourceEquipment.resource_id == resource_id,
            ResourceEquipment.equipment == equipment,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_resource(self, resource_id: int) -> list[ResourceEquipment]:
        stmt = (
            select(ResourceEquipment)
            .where(ResourceEquipment.resource_id == resource_id)
            .order_by(ResourceEquipment.id)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def delete_assignment(self, assignment: ResourceEquipment) -> None:
        await self._session.delete(assignment)
        await self._session.flush()

    async def find_missing(self, resource_id: int, equipment_codes: list[str]) -> list[str]:
        if not equipment_codes:
            return []
        stmt = select(ResourceEquipment.equipment).where(
            ResourceEquipment.resource_id == resource_id,
            ResourceEquipment.equipment.in_(equipment_codes),
        )
        result = await self._session.execute(stmt)
        present = set(result.scalars().all())
        return [code for code in equipment_codes if code not in present]

    async def add_requirements(self, booking_id: int, equipment_codes: list[str]) -> None:
        for code in equipment_codes:
            self._session.add(BookingRequiredEquipment(booking_id=booking_id, equipment=code))
        await self._session.flush()

    async def list_codes_for_booking(self, booking_id: int) -> list[str]:
        stmt = (
            select(BookingRequiredEquipment.equipment)
            .where(BookingRequiredEquipment.booking_id == booking_id)
            .order_by(BookingRequiredEquipment.id)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def is_required_by_future_booking(
        self, resource_id: int, equipment: str, now: datetime
    ) -> bool:
        stmt = (
            select(BookingRequiredEquipment.id)
            .join(Booking, Booking.id == BookingRequiredEquipment.booking_id)
            .where(
                Booking.resource_id == resource_id,
                BookingRequiredEquipment.equipment == equipment,
                Booking.status.in_(("pending", "confirmed")),
                Booking.ends_at > now,
            )
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.first() is not None
