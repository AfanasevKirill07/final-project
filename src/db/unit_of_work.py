"""Unit of Work: граница транзакции задаётся на уровне сценария.

Репозитории только выполняют запросы и делают ``flush()`` — коммит
вызывает сервисный слой в конце сценария через ``UnitOfWork.commit()``.
Так одна бизнес-операция (например, создание брони вместе с записью
идемпотентности) попадает в одну транзакцию.

Объекты перед закрытием сессии expunge-ятся: откат читающей транзакции
и закрытие сессии иначе истекли бы уже загруженные атрибуты, и роутер
не смог бы прочитать возвращённый сервисом объект.
"""

from __future__ import annotations

from src.repositories.booking_repository import BookingRepository
from src.repositories.equipment_repository import EquipmentRepository
from src.repositories.idempotency_repository import IdempotencyRepository
from src.repositories.resource_repository import ResourceRepository
from src.repositories.user_repository import UserRepository


class UnitOfWork:
    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory
        self.session = None
        self._committed = False
        self.users: UserRepository | None = None
        self.resources: ResourceRepository | None = None
        self.bookings: BookingRepository | None = None
        self.equipment: EquipmentRepository | None = None
        self.idempotency: IdempotencyRepository | None = None

    async def __aenter__(self) -> UnitOfWork:
        self.session = self._session_factory()
        self.users = UserRepository(self.session)
        self.resources = ResourceRepository(self.session)
        self.bookings = BookingRepository(self.session)
        self.equipment = EquipmentRepository(self.session)
        self.idempotency = IdempotencyRepository(self.session)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        try:
            self.session.expunge_all()
            if exc_type is not None or not self._committed:
                # Транзакция, по которой не было явного commit(), откатывается:
                # чтение без записи не должно ничего фиксировать случайно.
                await self.session.rollback()
        finally:
            await self.session.close()
        self.session = None

    async def commit(self) -> None:
        await self.session.commit()
        self._committed = True
