"""Unit-тесты клиента производственного календаря (без сети).

Транспорт мокается через httpx.MockTransport: повторы, кэш и запасное
правило проверяются точно, по числу фактических вызовов.
"""

from __future__ import annotations

from datetime import date, timedelta

import httpx

from src.clients.calendar_client import CalendarClient


def _weekday_on_or_after(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _saturday_on_or_after(day: date) -> date:
    while day.weekday() != 5:
        day += timedelta(days=1)
    return day


def _make_client(handler, *, max_attempts=3, cache_ttl=3600.0):
    http_client = httpx.AsyncClient(
        base_url="http://calendar.test",
        transport=httpx.MockTransport(handler),
    )
    return CalendarClient(
        http_client,
        max_attempts=max_attempts,
        backoff_base_seconds=0.01,
        cache_ttl_seconds=cache_ttl,
    )


async def test_working_day_is_cached_second_call_does_not_hit_transport():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, text="0")

    client = _make_client(handler)
    monday = _weekday_on_or_after(date(2026, 9, 7))

    first = await client.is_working_day(monday)
    second = await client.is_working_day(monday)

    assert first.is_working_day is True and first.stale is False
    assert second.is_working_day is True and second.stale is False
    assert len(calls) == 1, "тот же день не должен запрашиваться дважды"


async def test_retries_on_5xx_then_succeeds():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] < 3:
            return httpx.Response(500, text="upstream down")
        return httpx.Response(200, text="0")

    client = _make_client(handler)
    result = await client.is_working_day(_weekday_on_or_after(date(2026, 9, 7)))

    assert result.is_working_day is True
    assert result.stale is False
    assert calls["count"] == 3


async def test_no_retry_on_4xx_and_weekday_fallback_is_stale():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(404, text="not found")

    client = _make_client(handler)
    result = await client.is_working_day(_weekday_on_or_after(date(2026, 9, 7)))

    assert result.is_working_day is True
    assert result.stale is True
    assert calls["count"] == 1, "на 4xx повторов быть не должно"


async def test_weekend_fallback_when_calendar_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    client = _make_client(handler)
    saturday = _saturday_on_or_after(date.today() + timedelta(days=1))
    result = await client.is_working_day(saturday)

    assert result.is_working_day is False
    assert result.stale is True


async def test_timeouts_are_retried_then_fallback():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        raise httpx.ConnectTimeout("timed out", request=request)

    client = _make_client(handler, max_attempts=3)
    result = await client.is_working_day(_weekday_on_or_after(date(2026, 9, 7)))

    assert result.is_working_day is True
    assert result.stale is True
    assert calls["count"] == 3


async def test_expired_cache_entry_is_used_as_stale_on_error():
    state = {"mode": "ok"}
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if state["mode"] == "ok":
            return httpx.Response(200, text="0")
        return httpx.Response(500, text="down")

    # TTL=0: запись кэша сразу истекла, но при недоступности календаря
    # именно она (а не правило пн—пт) даёт ответ с пометкой stale.
    client = _make_client(handler, cache_ttl=0.0)
    day = _weekday_on_or_after(date(2026, 9, 7))

    first = await client.is_working_day(day)
    assert first.stale is False

    state["mode"] = "fail"
    second = await client.is_working_day(day)
    assert second.is_working_day is True
    assert second.stale is True
    assert calls["count"] == 1 + 3
