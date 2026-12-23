"""Доменные исключения.

Сервисный слой бросает только эти исключения и ничего не знает про HTTP:
коды и HTTP-статусы присваиваются здесь один раз, а в HTTP-конвертацию
они превращаются единственным обработчиком в ``src/main.py``.
"""

from __future__ import annotations


class DomainError(Exception):
    """Базовая доменная ошибка с машинным кодом для ErrorResponse."""

    http_status: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.details: list[dict[str, str]] = details or []


class NotFoundError(DomainError):
    http_status = 404
    code = "NOT_FOUND"


class ForbiddenError(DomainError):
    http_status = 403
    code = "FORBIDDEN"


class UnauthorizedError(DomainError):
    http_status = 401
    code = "UNAUTHORIZED"


class BadRequestError(DomainError):
    http_status = 400
    code = "INVALID_REQUEST"


class ConflictError(DomainError):
    http_status = 409
    code = "CONFLICT"


class ValidationDomainError(DomainError):
    http_status = 422
    code = "VALIDATION_ERROR"
