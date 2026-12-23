"""Фабрика асинхронного движка и сессий SQLAlchemy."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def create_session_factory(database_url: str):
    """Создать (engine, session_factory) для асинхронного SQLAlchemy 2.x.

    ``expire_on_commit=False`` — объекты можно спокойно отдавать из
    сервисного слоя в роутер после коммита, не вызывая ленивой загрузки
    в асинхронном контексте.
    """
    engine = create_async_engine(database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory
