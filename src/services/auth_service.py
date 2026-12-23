"""Аутентификация: проверка логина/пароля и выдача токена."""

from __future__ import annotations

import asyncio

from src.config import Settings
from src.db.unit_of_work import UnitOfWork
from src.domain.exceptions import UnauthorizedError
from src.security import create_access_token, verify_password


class AuthService:
    def __init__(self, session_factory, settings: Settings) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def issue_token(self, username: str, password: str) -> str:
        async with UnitOfWork(self._session_factory) as uow:
            user = await uow.users.get_by_username(username)
            if user is None:
                raise UnauthorizedError("Неверные имя пользователя или пароль")
            # PBKDF2 — CPU-bound хеш: не блокируем event loop.
            password_ok = await asyncio.to_thread(verify_password, password, user.password_hash)
            if not password_ok:
                raise UnauthorizedError("Неверные имя пользователя или пароль")
            return create_access_token(
                user_id=user.id,
                username=user.username,
                role=user.role,
                secret=self._settings.auth_secret_key,
                ttl_minutes=self._settings.auth_token_ttl_minutes,
            )
