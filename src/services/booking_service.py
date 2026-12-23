"""Брони: сценарии создания, подтверждения, отмены и просмотра.

Порядок в создании брони важен (см. DECISIONS.md):
1) синтаксические правила интервала — без базы и без внешних вызовов;
2) идемпотентный повтор — короткая читающая транзакция;
3) производственный календарь — вне транзакции базы, чтобы не держать
   соединение во время HTTP-вызова и его повторов;
4) ресурсные правила и вставка — в одной транзакции сценария;
   непересечение при гонке гарантирует ограничение базы, а не проверка выше.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from src.clients.calendar_client import CalendarClient, CalendarResult
from src.config import Settings
from src.db.models import Booking
from src.db.unit_of_work import UnitOfWork
from src.domain.enums import BookingStatus, UserRole
from src.domain.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationDomainError,
)
from src.schemas.bookings import CreateBookingRequest

logger = logging.getLogger(__name__)

_MIN_DURATION = timedelta(minutes=15)
_MAX_DURATION = timedelta(hours=8)
_SORT_FIELDS = ("starts_at", "-starts_at", "created_at", "-created_at")


def _now() -> datetime:
    return datetime.now(UTC)


def _request_hash(payload: CreateBookingRequest, equipment_codes: list[str]) -> str:
    canonical = {
        "resource_id": payload.resource_id,
        "starts_at": payload.starts_at.astimezone(UTC).isoformat(),
        "ends_at": payload.ends_at.astimezone(UTC).isoformat(),
        "comment": payload.comment,
        "required_equipment": equipment_codes,
    }
    encoded = json.dumps(canonical, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_interval(payload: CreateBookingRequest, now: datetime) -> None:
    details: list[dict[str, str]] = []
    starts_at = payload.starts_at
    ends_at = payload.ends_at

    if ends_at <= starts_at:
        details.append(
            {
                "field": "ends_at",
                "issue": "business_rule",
                "message": "Окончание брони должно быть позже её начала",
            }
        )
    else:
        duration = ends_at - starts_at
        if duration < _MIN_DURATION:
            details.append(
                {
                    "field": "ends_at",
                    "issue": "business_rule",
                    "message": "Минимальная длительность брони — 15 минут",
                }
            )
        elif duration > _MAX_DURATION:
            details.append(
                {
                    "field": "ends_at",
                    "issue": "business_rule",
                    "message": "Длительность брони не может превышать 8 часов",
                }
            )

    if starts_at.minute % 15 != 0 or starts_at.second != 0 or starts_at.microsecond != 0:
        details.append(
            {
                "field": "starts_at",
                "issue": "business_rule",
                "message": "Начало брони должно быть кратно 15 минутам",
            }
        )

    if starts_at <= now:
        details.append(
            {
                "field": "starts_at",
                "issue": "business_rule",
                "message": "Бронировать можно только будущее время",
            }
        )

    if details:
        raise ValidationDomainError("Некорректные данные брони", details=details)


class BookingService:
    def __init__(
        self,
        session_factory,
        settings: Settings,
        calendar_client: CalendarClient | None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._calendar = calendar_client

    # ---- создание ----------------------------------------------------

    async def create_booking(
        self, payload: CreateBookingRequest, user_id: int, idempotency_key: str
    ) -> Booking:
        now = _now()
        _validate_interval(payload, now)
        equipment_codes = sorted({code.value for code in payload.required_equipment})
        request_hash = _request_hash(payload, equipment_codes)

        replayed = await self._find_idempotent_replay(user_id, idempotency_key, request_hash)
        if replayed is not None:
            return replayed

        calendar_result = await self._check_working_day(payload)
        stale = calendar_result.stale

        try:
            async with UnitOfWork(self._session_factory) as uow:
                booking = await self._create_in_transaction(
                    uow,
                    payload,
                    user_id,
                    idempotency_key,
                    request_hash,
                    equipment_codes,
                    stale,
                    now,
                )
                await uow.commit()
                return booking
        except IntegrityError as exc:
            # Гонка за слот или за ключ идемпотентности проигралась на уровне
            # базы. После отката повторяем поиск по ключу: если конкурент
            # создал нашу запись — это повтор; иначе слот занят.
            logger.info("booking insert lost a race: %s", type(exc).__name__)
            replayed = await self._find_idempotent_replay(user_id, idempotency_key, request_hash)
            if replayed is not None:
                return replayed
            raise ConflictError("Это время уже занято", code="SLOT_TAKEN") from None

    async def _find_idempotent_replay(
        self, user_id: int, key: str, request_hash: str
    ) -> Booking | None:
        async with UnitOfWork(self._session_factory) as uow:
            record = await uow.idempotency.get(user_id, key)
            if record is None:
                return None
            if record.request_hash != request_hash:
                raise ConflictError(
                    "Ключ идемпотентности уже использован с другим телом запроса",
                    code="IDEMPOTENCY_MISMATCH",
                )
            if record.booking_id is None:
                return None
            return await uow.bookings.get_by_id(record.booking_id)

    async def _check_working_day(self, payload: CreateBookingRequest) -> CalendarResult:
        day = payload.starts_at.date()
        if self._calendar is None:
            return CalendarResult(is_working_day=day.weekday() < 5, stale=True)
        result = await self._calendar.is_working_day(day)
        if not result.is_working_day:
            raise ValidationDomainError(
                "Некорректные данные брони",
                code="NON_WORKING_DAY",
                details=[
                    {
                        "field": "starts_at",
                        "issue": "business_rule",
                        "message": "Бронирование возможно только в рабочий день",
                    }
                ],
            )
        return result

    async def _create_in_transaction(
        self,
        uow: UnitOfWork,
        payload: CreateBookingRequest,
        user_id: int,
        idempotency_key: str,
        request_hash: str,
        equipment_codes: list[str],
        stale: bool,
        now: datetime,
    ) -> Booking:
        existing = await uow.idempotency.get(user_id, idempotency_key)
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ConflictError(
                    "Ключ идемпотентности уже использован с другим телом запроса",
                    code="IDEMPOTENCY_MISMATCH",
                )
            booking = await uow.bookings.get_by_id(existing.booking_id)
            if booking is not None:
                return booking

        await uow.bookings.lock_user_for_booking(user_id)

        resource = await uow.resources.get_by_id(payload.resource_id)
        if resource is None:
            raise NotFoundError("Переговорка не найдена")
        if not resource.is_active:
            raise ConflictError("Переговорка неактивна", code="RESOURCE_INACTIVE")

        missing = await uow.equipment.find_missing(payload.resource_id, equipment_codes)
        if missing:
            raise ConflictError(
                "У переговорки нет требуемого оборудования: " + ", ".join(missing),
                code="EQUIPMENT_UNAVAILABLE",
            )

        active_count = await uow.bookings.count_active(user_id, payload.resource_id, now)
        if active_count >= self._settings.max_active_bookings:
            raise ConflictError(
                "Достигнут лимит активных броней",
                code="BOOKING_LIMIT_REACHED",
            )

        overlapping = await uow.bookings.exists_overlapping(
            payload.resource_id, payload.starts_at, payload.ends_at
        )
        if overlapping:
            raise ConflictError("Это время уже занято", code="SLOT_TAKEN")

        booking = Booking(
            resource_id=payload.resource_id,
            user_id=user_id,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            comment=payload.comment,
            calendar_data_stale=stale,
        )
        created = await uow.bookings.create(booking)
        if equipment_codes:
            await uow.equipment.add_requirements(created.id, equipment_codes)
        await uow.idempotency.create(
            user_id=user_id,
            key=idempotency_key,
            request_hash=request_hash,
            booking_id=created.id,
        )
        return created

    # ---- чтение ------------------------------------------------------

    async def list_bookings(
        self,
        *,
        actor_user_id: int,
        actor_role: str,
        resource_id: int | None,
        booking_status: str | None,
        time_from: datetime | None,
        time_to: datetime | None,
        sort: str,
        limit: int,
        offset: int,
    ) -> tuple[list[Booking], int, int]:
        if sort not in _SORT_FIELDS:
            raise BadRequestError(
                "Недопустимое значение параметра sort: "
                "допустимы поля starts_at и created_at с необязательным минусом"
            )
        descending = sort.startswith("-")
        sort_field = sort[1:] if descending else sort
        effective_limit = max(1, min(limit, 100))
        # Обычный сотрудник видит только свои брони; администратор — все
        # (осознанное решение, см. DECISIONS.md, вопрос к заказчику).
        visible_user_id = None if actor_role == UserRole.ADMIN.value else actor_user_id

        async with UnitOfWork(self._session_factory) as uow:
            items, total = await uow.bookings.list_bookings(
                user_id=visible_user_id,
                resource_id=resource_id,
                status=booking_status,
                time_from=time_from,
                time_to=time_to,
                sort_field=sort_field,
                descending=descending,
                limit=effective_limit,
                offset=offset,
            )
            return items, total, effective_limit

    async def _get_owned_or_visible(
        self, uow: UnitOfWork, booking_id: int, actor_user_id: int, actor_role: str
    ) -> Booking:
        booking = await uow.bookings.get_by_id(booking_id)
        if booking is None:
            raise NotFoundError("Бронь не найдена")
        if booking.user_id != actor_user_id and actor_role != UserRole.ADMIN.value:
            raise ForbiddenError("Бронь принадлежит другому пользователю")
        return booking

    async def get_booking(self, booking_id: int, actor_user_id: int, actor_role: str) -> Booking:
        async with UnitOfWork(self._session_factory) as uow:
            return await self._get_owned_or_visible(uow, booking_id, actor_user_id, actor_role)

    # ---- переходы ----------------------------------------------------

    async def confirm_booking(self, booking_id: int, actor_user_id: int) -> Booking:
        async with UnitOfWork(self._session_factory) as uow:
            booking = await self._get_mine(uow, booking_id, actor_user_id)
            current = booking.status
            if current == BookingStatus.PENDING.value and self._is_expired(booking):
                await uow.bookings.update_status(booking, BookingStatus.CANCELLED.value)
                await uow.commit()
                raise ConflictError(
                    "Срок подтверждения брони истёк, бронь отменена",
                    code="INVALID_STATE",
                )
            if current != BookingStatus.PENDING.value:
                raise ConflictError(
                    "Подтвердить можно только бронь в ожидании подтверждения",
                    code="INVALID_STATE",
                )
            updated = await uow.bookings.update_status(booking, BookingStatus.CONFIRMED.value)
            await uow.commit()
            return updated

    async def cancel_booking(self, booking_id: int, actor_user_id: int) -> Booking:
        async with UnitOfWork(self._session_factory) as uow:
            booking = await self._get_mine(uow, booking_id, actor_user_id)
            current = booking.status
            if current == BookingStatus.CANCELLED.value:
                raise ConflictError("Бронь уже отменена", code="INVALID_STATE")
            updated = await uow.bookings.update_status(booking, BookingStatus.CANCELLED.value)
            await uow.commit()
            return updated

    async def _get_mine(self, uow: UnitOfWork, booking_id: int, actor_user_id: int) -> Booking:
        booking = await uow.bookings.get_by_id(booking_id)
        if booking is None:
            raise NotFoundError("Бронь не найдена")
        if booking.user_id != actor_user_id:
            raise ForbiddenError("Операция доступна только владельцу брони")
        return booking

    def _is_expired(self, booking: Booking) -> bool:
        ttl = timedelta(minutes=self._settings.pending_booking_ttl_minutes)
        created_at = booking.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        return created_at + ttl <= _now()
