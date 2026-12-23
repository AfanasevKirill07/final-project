"""Точка сборки приложения.

Здесь (и только здесь) доменные исключения переводятся в HTTP,
создаётся единственный экземпляр httpx-клиента календаря и запускается
фоновая задача автоотмены. Роутеры и сервисы об этих вещах не знают.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.clients.calendar_client import CalendarClient
from src.config import Settings
from src.db.models import Base
from src.db.session import create_session_factory
from src.domain.exceptions import DomainError
from src.routers import auth, bookings, equipment, resources, system
from src.services.booking_expiry import run_booking_expiry_loop
from src.services.seed_service import seed_users

logger = logging.getLogger(__name__)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "req_unknown")


def _error_body(request: Request, code: str, message: str, details: list) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": _request_id(request),
        }
    }


async def _domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    body = _error_body(request, exc.code, exc.message, exc.details)
    return JSONResponse(status_code=exc.http_status, content=body)


def _validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    for error in exc.errors():
        loc = [str(part) for part in error.get("loc", ())]
        if loc and loc[0] in ("body", "query", "header", "path"):
            loc = loc[1:]
        field = ".".join(loc)
        issue_type = str(error.get("type", "validation_error"))
        issue = {
            "missing": "required",
            "greater_than_equal": "minimum",
            "less_than_equal": "maximum",
            "string_too_short": "minimum",
            "string_too_long": "maximum",
            "enum": "enum",
            "value_error": "business_rule",
            "missing_required_header": "required",
        }.get(issue_type, issue_type)
        details.append(
            {
                "field": field,
                "issue": issue,
                "message": str(error.get("msg", "Некорректное значение")),
            }
        )
    return details


async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    body = _error_body(
        request,
        "VALIDATION_ERROR",
        "Некорректные данные запроса",
        _validation_details(exc),
    )
    return JSONResponse(status_code=422, content=body)


async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code_by_status = {
        400: "INVALID_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        405: "INVALID_REQUEST",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
    }
    code = code_by_status.get(exc.status_code, "INTERNAL_ERROR")
    message = {
        404: "Запрошенный ресурс не найден",
        405: "Метод не разрешён для этого адреса",
    }.get(exc.status_code, "Ошибка запроса")
    body = _error_body(request, code, message, [])
    return JSONResponse(status_code=exc.status_code, content=body)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Клиенту — ничего лишнего: ни stack trace, ни SQL, ни имён таблиц.
    logger.exception("unhandled error")
    body = _error_body(request, "INTERNAL_ERROR", "Внутренняя ошибка сервиса", [])
    return JSONResponse(status_code=500, content=body)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    engine = app.state.engine
    session_factory = app.state.session_factory

    if settings.auto_create_tables:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    await seed_users(session_factory, settings)

    # Единственный экземпляр httpx-клиента на приложение: создаётся при
    # старте, таймауты раздельно на соединение и ответ, закрывается
    # при остановке. Все вызовы календаря идут через него.
    timeout = httpx.Timeout(
        connect=settings.calendar_connect_timeout,
        read=settings.calendar_read_timeout,
        write=settings.calendar_write_timeout,
        pool=settings.calendar_pool_timeout,
    )
    http_client = httpx.AsyncClient(
        base_url=settings.calendar_base_url.rstrip("/"), timeout=timeout
    )
    app.state.calendar_http_client = http_client
    app.state.calendar_client = CalendarClient(
        http_client,
        max_attempts=settings.calendar_max_attempts,
        backoff_base_seconds=settings.calendar_backoff_base,
        cache_ttl_seconds=settings.calendar_cache_ttl_seconds,
    )

    expiry_task = asyncio.create_task(
        run_booking_expiry_loop(
            session_factory,
            interval_seconds=settings.booking_expiry_interval_seconds,
            pending_ttl_minutes=settings.pending_booking_ttl_minutes,
        )
    )
    try:
        yield
    finally:
        expiry_task.cancel()
        try:
            await expiry_task
        except asyncio.CancelledError:
            pass
        await http_client.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or Settings()
    engine, session_factory = create_session_factory(resolved_settings.database_url)

    app = FastAPI(
        title="Meeting Room Booking API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.calendar_client = None
    app.state.calendar_http_client = None

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = f"req_{uuid.uuid4().hex[:12]}"
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        return response

    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)

    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(resources.router, prefix="/api/v1")
    app.include_router(bookings.router, prefix="/api/v1")
    app.include_router(equipment.router, prefix="/api/v1")
    app.include_router(system.router, prefix="/api/v1")
    app.include_router(system.router, include_in_schema=False)
    return app


app = create_app()
