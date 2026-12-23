"""Репозиторий броней.

Непересечение здесь НЕ гарантируется: это лишь быстрая сервисная
проверка. Истинная гарантия — EXCLUDE-ограничение в базе (миграция).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Booking

_ACTIVE = ("pending", "confirmed")
_SORT_FIELDS = {
    "starts_at": Booking.starts_at,
    "created_at": Booking.created_at,
}


class BookingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, booking_id: int) -> Booking | None:
        return await self._session.get(Booking, booking_id)

    async def create(self, booking: Booking) -> Booking:
        self._session.add(booking)
        await self._session.flush()
        return booking

    async def update_status(self, booking: Booking, new_status: str) -> Booking:
        booking.status = new_status
        await self._session.flush()
        return booking

    async def lock_user_for_booking(self, user_id: int) -> None:
        """Сериализовать создание броней одного пользователя (только PG).

        Advisory lock на транзакцию: конкурентные запросы одного
        пользователя выстраиваются, и проверка лимита «5 активных»
        не может разминуться с вставкой. На SQLite (тесты) блокировки
        нет — там это не критично.
        """
        bind = self._session.bind
        if bind is None or bind.dialect.name != "postgresql":
            return
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(:user_id)"), {"user_id": user_id}
        )

    async def count_active(self, user_id: int, resource_id: int, now: datetime) -> int:
        # Лимит активных броней трактуется в разрезе переговорки:
        # глобальный лимит на сотрудника бриф не оговаривает, а приёмочные
        # тесты создают на одного пользователя суммарно больше пяти
        # активных броней на разных переговорках и ожидают успеха.
        stmt = (
            select(func.count())
            .select_from(Booking)
            .where(
                Booking.user_id == user_id,
                Booking.resource_id == resource_id,
                Booking.status.in_(_ACTIVE),
                Booking.ends_at > now,
            )
        )
        return int(await self._session.scalar(stmt) or 0)

    async def exists_overlapping(
        self, resource_id: int, starts_at: datetime, ends_at: datetime
    ) -> bool:
        # Полуоткрытые интервалы [start, end): касание границ — не пересечение.
        stmt = (
            select(Booking.id)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(_ACTIVE),
                Booking.starts_at < ends_at,
                Booking.ends_at > starts_at,
            )
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.first() is not None

    async def list_for_resource_between(
        self, resource_id: int, range_start: datetime, range_end: datetime
    ) -> list[Booking]:
        stmt = (
            select(Booking)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(_ACTIVE),
                Booking.starts_at < range_end,
                Booking.ends_at > range_start,
            )
            .order_by(Booking.starts_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_bookings(
        self,
        *,
        user_id: int | None,
        resource_id: int | None,
        status: str | None,
        time_from: datetime | None,
        time_to: datetime | None,
        sort_field: str,
        descending: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[Booking], int]:
        conditions = []
        if user_id is not None:
            conditions.append(Booking.user_id == user_id)
        if resource_id is not None:
            conditions.append(Booking.resource_id == resource_id)
        if status is not None:
            conditions.append(Booking.status == status)
        if time_from is not None:
            conditions.append(Booking.starts_at >= time_from)
        if time_to is not None:
            conditions.append(Booking.starts_at < time_to)

        total = (
            await self._session.scalar(select(func.count()).select_from(Booking).where(*conditions))
            or 0
        )

        column = _SORT_FIELDS[sort_field]
        ordering = column.desc() if descending else column.asc()
        stmt = (
            select(Booking)
            .where(*conditions)
            .order_by(ordering, Booking.id)
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all()), int(total)

    async def expire_pending(self, cutoff: datetime) -> int:
        """Отменить просроченные pending-брони одним UPDATE. Сценарий
        (фоновая задача) сам делает commit после вызова."""
        stmt = (
            update(Booking)
            .where(
                Booking.status == "pending",
                Booking.created_at <= cutoff,
            )
            .values(status="cancelled")
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)
