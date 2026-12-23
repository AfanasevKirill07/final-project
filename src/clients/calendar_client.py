"""Асинхронный клиент производственного календаря (isdayoff.ru-совместимый).

Контракт внешнего сервиса: ``GET /{YYYYMMDD}`` -> ``0`` рабочий день,
``1`` выходной, ``100`` некорректная дата.

Правила устойчивости:
- один ``httpx.AsyncClient`` на приложение (создаётся при старте в lifespan
  и передаётся сюда через конструктор; этот модуль клиент не создаёт);
- таймаут задаётся при создании клиента — раздельно на соединение и ответ;
- повторные попытки только при таймауте/сетевой ошибке и ответах 5xx,
  с растущей паузой и случайной добавкой; на 4xx повторов нет;
- ответы кэшируются короткое время (TTL в настройках), а при недоступности
  календаря истёкшая запись кэша используется как значение с флагом stale;
- если кэша нет — запасное правило «понедельник—пятница рабочие», stale=True.
Календарь никогда не роняет бизнес-операцию: недоступность превращается
в приблизительный ответ с честным флагом.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from datetime import date

import httpx


@dataclass(frozen=True)
class CalendarResult:
    is_working_day: bool
    stale: bool


class CalendarClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        max_attempts: int = 3,
        backoff_base_seconds: float = 0.3,
        cache_ttl_seconds: float = 3.0,
    ) -> None:
        self._http = http_client
        self._max_attempts = max(1, max_attempts)
        self._backoff_base = backoff_base_seconds
        self._cache_ttl = cache_ttl_seconds
        self._cache: dict[date, tuple[bool, float]] = {}
        # Один замок на все загрузки: одновременные промахи кэша по одному
        # дню схлопываются в один внешний вызов (double-checked locking).
        self._fetch_lock = asyncio.Lock()

    async def is_working_day(self, day: date) -> CalendarResult:
        fresh = self._fresh_cached(day)
        if fresh is not None:
            return CalendarResult(is_working_day=fresh, stale=False)

        async with self._fetch_lock:
            fresh = self._fresh_cached(day)
            if fresh is not None:
                return CalendarResult(is_working_day=fresh, stale=False)
            fetched = await self._fetch_with_retries(day)
            if fetched is not None:
                self._cache[day] = (fetched, time.monotonic())
                return CalendarResult(is_working_day=fetched, stale=False)
            cached = self._cache.get(day)
            if cached is not None:
                # Stale-while-error: старое (уже истёкшее по TTL) значение всё
                # ещё точнее календарного «пн—пт», но честно помечено stale.
                return CalendarResult(is_working_day=cached[0], stale=True)
            return CalendarResult(is_working_day=day.weekday() < 5, stale=True)

    def _fresh_cached(self, day: date) -> bool | None:
        cached = self._cache.get(day)
        if cached is not None and time.monotonic() - cached[1] < self._cache_ttl:
            return cached[0]
        return None

    async def _fetch_with_retries(self, day: date) -> bool | None:
        path = f"/{day:%Y%m%d}"
        for attempt in range(1, self._max_attempts + 1):
            retryable = False
            try:
                response = await self._http.get(path)
            except (httpx.TimeoutException, httpx.NetworkError):
                retryable = True
            else:
                if response.status_code >= 500:
                    retryable = True
                elif 400 <= response.status_code < 500:
                    return None  # на 4xx повторов нет
                else:
                    body = response.text.strip()
                    if body == "0":
                        return True
                    if body == "1":
                        return False
                    return None  # "100" и прочее странное — как недоступность

            if retryable and attempt < self._max_attempts:
                pause = self._backoff_base * (2 ** (attempt - 1))
                pause += random.uniform(0, self._backoff_base)
                await asyncio.sleep(pause)
        return None
