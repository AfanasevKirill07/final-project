"""Собственные интеграционные тесты (не приёмочные).

Ходят через HTTP в приложение на SQLite с моком производственного
календаря: сеть не нужна, таблицы создаёт авто-создание из настроек
теста, сид пользователей выполняет обычный lifespan приложения.

Здесь: расширение «оборудование» (10 тестов, включая конфликтные
правила) и несколько собственных проверок ядра.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api.deps import get_calendar_client
from src.clients.calendar_client import CalendarClient
from src.config import Settings
from src.main import create_app

MSK = timezone(timedelta(hours=3))
PASSWORDS = {"alice": "alice-secret", "bob": "bob-secret", "admin": "admin-secret"}


def _calendar_handler(request: httpx.Request) -> httpx.Response:
    day_str = request.url.path.strip("/")
    parsed = datetime.strptime(day_str, "%Y%m%d").date()
    return httpx.Response(200, text="1" if parsed.weekday() >= 5 else "0")


@pytest.fixture()
def client(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        auto_create_tables=True,
        booking_expiry_interval_seconds=60.0,
        calendar_backoff_base=0.01,
    )
    app = create_app(settings)
    fake_http = httpx.AsyncClient(
        base_url="http://calendar.test",
        transport=httpx.MockTransport(_calendar_handler),
    )
    fake_calendar = CalendarClient(
        fake_http, max_attempts=3, backoff_base_seconds=0.01, cache_ttl_seconds=3600.0
    )
    app.dependency_overrides[get_calendar_client] = lambda: fake_calendar
    with TestClient(app) as test_client:
        yield test_client


def _token(client: TestClient, username: str) -> str:
    response = client.post(
        "/api/v1/auth/token",
        json={"username": username, "password": PASSWORDS[username]},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_resource(client: TestClient, admin_token: str, **extra) -> dict:
    payload = {"name": f"Room-{uuid4().hex[:8]}", "capacity": 6, **extra}
    response = client.post("/api/v1/resources", json=payload, headers=_auth(admin_token))
    assert response.status_code == 201, response.text
    return response.json()


def _next_working_day(offset_days: int = 7) -> date:
    day = date.today() + timedelta(days=offset_days)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _slot(resource_id: int, hour: int = 10, minutes: int = 60, **extra) -> dict:
    day = _next_working_day()
    starts = datetime.combine(day, time(hour, 0), tzinfo=MSK)
    return {
        "resource_id": resource_id,
        "starts_at": starts.isoformat(),
        "ends_at": (starts + timedelta(minutes=minutes)).isoformat(),
        **extra,
    }


def _create_booking(client: TestClient, token: str, payload: dict, key: str | None = None):
    headers = {**_auth(token), "Idempotency-Key": key or str(uuid4())}
    return client.post("/api/v1/bookings", json=payload, headers=headers)


# ---------------------------------------------------------------------------
# Расширение: оборудование
# ---------------------------------------------------------------------------


def test_admin_assigns_equipment_and_lists_it(client):
    admin = _token(client, "admin")
    room = _make_resource(client, admin)

    response = client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "projector"},
        headers=_auth(admin),
    )
    assert response.status_code == 201, response.text
    assert response.json()["equipment"] == "projector"
    assert str(room["id"]) in response.headers["Location"]

    listing = client.get(f"/api/v1/resources/{room['id']}/equipment", headers=_auth(admin))
    assert listing.status_code == 200
    assert [item["equipment"] for item in listing.json()["equipment"]] == ["projector"]


def test_duplicate_equipment_assignment_is_conflict(client):
    admin = _token(client, "admin")
    room = _make_resource(client, admin)
    url = f"/api/v1/resources/{room['id']}/equipment"

    first = client.post(url, json={"equipment": "screen"}, headers=_auth(admin))
    assert first.status_code == 201

    second = client.post(url, json={"equipment": "screen"}, headers=_auth(admin))
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "EQUIPMENT_ALREADY_ASSIGNED"


def test_non_admin_cannot_assign_equipment(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)

    response = client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "whiteboard"},
        headers=_auth(alice),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_assign_equipment_to_missing_resource_is_404(client):
    admin = _token(client, "admin")
    response = client.post(
        "/api/v1/resources/99999999/equipment",
        json={"equipment": "projector"},
        headers=_auth(admin),
    )
    assert response.status_code == 404


def test_resources_can_be_filtered_by_equipment(client):
    admin = _token(client, "admin")
    with_projector = _make_resource(client, admin)
    without = _make_resource(client, admin)
    client.post(
        f"/api/v1/resources/{with_projector['id']}/equipment",
        json={"equipment": "projector"},
        headers=_auth(admin),
    )

    response = client.get(
        "/api/v1/resources", params={"equipment": "projector"}, headers=_auth(admin)
    )
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["data"]}
    assert with_projector["id"] in ids
    assert without["id"] not in ids


def test_booking_with_available_required_equipment_succeeds(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)
    client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "video_conference"},
        headers=_auth(admin),
    )

    response = _create_booking(
        client, alice, _slot(room["id"], required_equipment=["video_conference"])
    )
    assert response.status_code == 201, response.text
    booking_id = response.json()["id"]

    requirements = client.get(
        f"/api/v1/bookings/{booking_id}/required-equipment", headers=_auth(alice)
    )
    assert requirements.status_code == 200
    assert requirements.json()["required_equipment"] == ["video_conference"]


def test_booking_with_missing_equipment_is_conflict(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)  # оборудования нет вовсе

    response = _create_booking(client, alice, _slot(room["id"], required_equipment=["projector"]))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EQUIPMENT_UNAVAILABLE"


def test_remove_equipment_in_use_by_future_booking_is_conflict(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)
    client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "projector"},
        headers=_auth(admin),
    )
    booked = _create_booking(client, alice, _slot(room["id"], required_equipment=["projector"]))
    assert booked.status_code == 201, booked.text

    response = client.delete(
        f"/api/v1/resources/{room['id']}/equipment/projector", headers=_auth(admin)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EQUIPMENT_IN_USE"


def test_remove_equipment_not_in_use_then_booking_fails_equipment(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)
    client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "flipchart"},
        headers=_auth(admin),
    )

    removed = client.delete(
        f"/api/v1/resources/{room['id']}/equipment/flipchart", headers=_auth(admin)
    )
    assert removed.status_code == 204

    listing = client.get(f"/api/v1/resources/{room['id']}/equipment", headers=_auth(admin))
    assert listing.json()["equipment"] == []

    booking = _create_booking(client, alice, _slot(room["id"], required_equipment=["flipchart"]))
    assert booking.status_code == 409


def test_required_equipment_forbidden_for_other_user(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    bob = _token(client, "bob")
    room = _make_resource(client, admin)
    client.post(
        f"/api/v1/resources/{room['id']}/equipment",
        json={"equipment": "screen"},
        headers=_auth(admin),
    )
    booked = _create_booking(client, alice, _slot(room["id"], required_equipment=["screen"]))
    assert booked.status_code == 201
    booking_id = booked.json()["id"]

    response = client.get(f"/api/v1/bookings/{booking_id}/required-equipment", headers=_auth(bob))
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Ядро: несколько собственных проверок поверх приёмочных
# ---------------------------------------------------------------------------


def test_health_is_public_and_bookings_require_auth(client):
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/health").status_code == 200
    response = client.get("/api/v1/bookings")
    assert response.status_code == 401
    assert response.json()["error"]["request_id"]


def test_adjacent_idempotent_replay_and_mismatch(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)

    key = str(uuid4())
    first = _create_booking(client, alice, _slot(room["id"], hour=10), key=key)
    assert first.status_code == 201, first.text
    adjacent = _create_booking(client, alice, _slot(room["id"], hour=11))
    assert adjacent.status_code == 201, adjacent.text

    replay = _create_booking(client, alice, _slot(room["id"], hour=10), key=key)
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]

    mismatch = _create_booking(client, alice, _slot(room["id"], hour=15), key=key)
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "IDEMPOTENCY_MISMATCH"


def test_cancel_frees_the_slot_for_rebooking(client):
    admin = _token(client, "admin")
    alice = _token(client, "alice")
    room = _make_resource(client, admin)
    payload = _slot(room["id"], hour=10)

    first = _create_booking(client, alice, payload)
    assert first.status_code == 201
    booking_id = first.json()["id"]

    cancelled = client.post(f"/api/v1/bookings/{booking_id}/cancel", headers=_auth(alice))
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    second = _create_booking(client, alice, payload)
    assert second.status_code == 201, second.text


def test_unknown_sort_field_is_400_and_pagination_shape(client):
    alice = _token(client, "alice")
    response = client.get("/api/v1/bookings", params={"sort": "nope"}, headers=_auth(alice))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"

    ok = client.get("/api/v1/bookings", headers=_auth(alice))
    assert ok.status_code == 200
    assert set(ok.json()["pagination"]) == {"total", "limit", "offset", "has_more"}
