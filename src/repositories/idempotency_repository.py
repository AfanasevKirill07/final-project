"""Репозиторий состояния идемпотентности.

Запись создаётся в той же транзакции, что и бронь: либо обе, либо ни одной.
Уникальный индекс (user_id, key) — последняя линия обороны при гонке
двух повторов с одним ключом.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import IdempotencyRecord


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: int, key: str) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.key == key,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self, *, user_id: int, key: str, request_hash: str, booking_id: int
    ) -> IdempotencyRecord:
        record = IdempotencyRecord(
            user_id=user_id, key=key, request_hash=request_hash, booking_id=booking_id
        )
        self._session.add(record)
        await self._session.flush()
        return record
