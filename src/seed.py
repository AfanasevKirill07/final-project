"""Отдельная команда сида: ``python -m src.seed``.

Создаёт пользователей alice/bob/admin, если их нет. Тот же сид
выполняется автоматически при старте приложения (lifespan).
"""

from __future__ import annotations

import asyncio

from src.config import Settings
from src.db.session import create_session_factory
from src.services.seed_service import seed_users


async def _main() -> None:
    settings = Settings()
    engine, session_factory = create_session_factory(settings.database_url)
    try:
        await seed_users(session_factory, settings)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
