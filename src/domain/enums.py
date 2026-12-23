"""Доменные перечисления."""

from enum import StrEnum


class BookingStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class EquipmentCode(StrEnum):
    """Расширение: виды оборудования переговорок."""

    PROJECTOR = "projector"
    WHITEBOARD = "whiteboard"
    VIDEO_CONFERENCE = "video_conference"
    SCREEN = "screen"
    FLIPCHART = "flipchart"
