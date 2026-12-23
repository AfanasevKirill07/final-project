"""Фоновая задача: автоотмена неподтверждённых броней старше TTL.

Запускается при старте приложения и корректно останавливается при
выключении (lifespan отменяет задачу и дожидается её завершения).
Цикл не умирает от transient-ошибок базы: исключение логируется,
и задача продолжает работу со следующим тиком.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from src.db.unit_of_work import UnitOfWork

logger = logging.getLogger(__name__)


async def run_booking_expiry_loop(
    session_factory, *, interval_seconds: float, pending_ttl_minutes: int
) -> None:
    while True:
        try:
            cutoff = datetime.now(UTC) - timedelta(minutes=pending_ttl_minutes)
            async with UnitOfWork(session_factory) as uow:
                cancelled = await uow.bookings.expire_pending(cutoff)
                await uow.commit()
            if cancelled:
                logger.info("expired pending bookings cancelled: %d", cancelled)
        except Exception:  # noqa: BLE001 — фоновая задача обязана пережить сбой базы
            logger.exception("booking expiry tick failed; will retry on next tick")
        await asyncio.sleep(interval_seconds)
