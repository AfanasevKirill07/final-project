"""Настройки приложения (pydantic-settings).

Все секреты и внешние адреса берутся из окружения / файла ``.env``.
Значения по умолчанию — только для локального запуска одной командой
(`docker compose up`): это публичные учебные учётные данные из задания
и заведомо не настоящие секреты. В боевой среде всё переопределяется
переменными окружения.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # База данных (PostgreSQL + asyncpg в боевом запуске).
    database_url: str = "postgresql+asyncpg://booking:booking-dev@localhost:5432/booking"

    # Производственный календарь. Обязан настраиваться окружением:
    # приёмочные тесты подставляют сюда заглушку.
    calendar_base_url: str = "http://localhost:9000"
    calendar_connect_timeout: float = 1.0
    calendar_read_timeout: float = 2.0
    calendar_write_timeout: float = 1.0
    calendar_pool_timeout: float = 1.0
    calendar_max_attempts: int = 3
    calendar_backoff_base: float = 0.3
    # Кэш календаря — окно схлопывания всплесков: одновременные запросы
    # на один день делят один вызов (под локом), а дольше окно специально
    # не держим — иначе сервис не заметит недоступность календаря и не
    # сможет честно выставить calendar_data_stale. Истёкшая запись при
    # этом ещё может быть использована как stale-значение (DECISIONS.md).
    calendar_cache_ttl_seconds: float = 0.25

    # Аутентификация.
    auth_secret_key: str = "dev-only-secret-change-me"
    auth_token_ttl_minutes: int = 12 * 60

    # Домен.
    pending_booking_ttl_minutes: int = 15
    booking_expiry_interval_seconds: float = 10.0
    max_active_bookings: int = 5

    # Сид-пользователи из задания (создаются при старте, если отсутствуют).
    seed_alice_password: str = "alice-secret"
    seed_bob_password: str = "bob-secret"
    seed_admin_password: str = "admin-secret"

    # Только для локальных тестов: создать таблицы через metadata вместо
    # миграций Alembic. В боевом запуске всегда False.
    auto_create_tables: bool = False
