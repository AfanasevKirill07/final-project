"""Сид пользователей из задания: создаёт отсутствующих при старте."""

from __future__ import annotations

import asyncio
import logging

from src.config import Settings
from src.db.models import User
from src.db.unit_of_work import UnitOfWork
from src.domain.enums import UserRole
from src.security import hash_password

logger = logging.getLogger(__name__)


async def seed_users(session_factory, settings: Settings) -> None:
    """Идемпотентно создать alice/bob/admin, если их ещё нет в базе.

    Существующие записи не трогаем: смена пароля через окружение после
    первого запуска не должна молча откатывать учётку.
    """
    specs = [
        ("alice", settings.seed_alice_password, UserRole.USER.value),
        ("bob", settings.seed_bob_password, UserRole.USER.value),
        ("admin", settings.seed_admin_password, UserRole.ADMIN.value),
    ]
    async with UnitOfWork(session_factory) as uow:
        created_any = False
        for username, password, role in specs:
            existing = await uow.users.get_by_username(username)
            if existing is not None:
                continue
            password_hash = await asyncio.to_thread(hash_password, password)
            await uow.users.create(User(username=username, password_hash=password_hash, role=role))
            created_any = True
        if created_any:
            await uow.commit()
            logger.info("seed users created")
