# Сервис бронирования переговорок

Backend-сервис по выданному контракту (`openapi.yaml`): пользователи
получают токен, администратор создаёт переговорки, сотрудники бронируют
их на рабочее время с защитой от пересечений на уровне базы данных,
идемпотентным созданием и деградацией при недоступности
производственного календаря.

**Расширение:** оборудование переговорок — назначение оборудования
(проектор, доска, ВКС, экран, флипчарт), фильтр переговорок по
оборудованию, требование оборудования в брони и конфликтные правила
на снятие «занятого» оборудования. Подробности — в `DECISIONS.md`.

## Быстрый старт

Одна команда поднимает PostgreSQL, заглушку календаря и сам сервис;
миграции применяются автоматически при старте приложения, сид
пользователей создаётся при старте:

```bash
docker compose up --build
```

- API: http://localhost:8000/api/v1
- Swagger: http://localhost:8000/docs
- Health: http://localhost:8000/api/v1/health

Сид-пользователи (заданы в брифе):

| Логин | Пароль | Роль |
|---|---|---|
| `alice` | `alice-secret` | сотрудник |
| `bob` | `bob-secret` | сотрудник |
| `admin` | `admin-secret` | администратор |

## Примеры

```bash
# 1. Токен сотрудника
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"username":"alice","password":"alice-secret"}' | \
  python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# 2. Администратор создаёт переговорку и назначает ей проектор
ADMIN=$(curl -s -X POST http://localhost:8000/api/v1/auth/token \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"admin-secret"}' | \
  python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")
curl -s -X POST http://localhost:8000/api/v1/resources \
  -H "Authorization: Bearer $ADMIN" -H 'Content-Type: application/json' \
  -d '{"name":"Комната 1","capacity":8}'
curl -s -X POST http://localhost:8000/api/v1/resources/1/equipment \
  -H "Authorization: Bearer $ADMIN" -H 'Content-Type: application/json' \
  -d '{"equipment":"projector"}'

# 3. Бронь с требованием проектора (дата — любой будущий рабочий день)
curl -s -X POST http://localhost:8000/api/v1/bookings \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(python3 -c 'import uuid; print(uuid.uuid4())')" \
  -d '{"resource_id":1,"starts_at":"2027-01-11T10:00:00+03:00",
       "ends_at":"2027-01-11T11:00:00+03:00",
       "required_equipment":["projector"]}'

# 4. Переговорки с проектором
curl -s "http://localhost:8000/api/v1/resources?equipment=projector" \
  -H "Authorization: Bearer $TOKEN"
```

## Архитектура

Три слоя, границы транзакций — на уровне сценариев (Unit of Work):

```
HTTP ─▶ routers/ ─▶ services/ ─▶ repositories/ ─▶ PostgreSQL
                     │  │
                     │  └────▶ clients/calendar_client ─▶ производственный календарь
                     └───────▶ фоновая автоотмена pending по истечении 15 минут
```

- `src/routers/` — только HTTP: параметры, коды ответов, заголовок `Location`.
  Никаких обращений к сессии базы и внешним клиентам.
- `src/services/` — бизнес-логика и границы транзакций; HTTP-зависимостей нет.
  Доменные исключения (`src/domain/exceptions.py`) переводятся в HTTP-коды
  одним обработчиком в `src/main.py`.
- `src/repositories/` — запросы SQLAlchemy, только `flush()`, без `commit()`.
- `src/db/unit_of_work.py` — Unit of Work: открывает сессию, даёт репозитории,
  коммит вызывает сервис в конце сценария.
- `src/clients/calendar_client.py` — асинхронный клиент календаря: один
  `httpx.AsyncClient` на приложение создаётся в lifespan, таймауты раздельно
  на соединение и ответ, повторы только при сетевых ошибках и 5xx, при
  недоступности — запасное правило «пн—пт» и `calendar_data_stale=true`.
- Непересечение броней гарантирует ограничение базы (`EXCLUDE USING gist`,
  миграция `0001_core`), а не проверка в коде.
- Фоновая задача отменяет неподтверждённые брони старше 15 минут и
  корректно останавливается при выключении.

Ключевые решения и неоднозначности брифа — в [`DECISIONS.md`](DECISIONS.md).

## Локальный запуск без Docker

Нужны Python 3.11+ и PostgreSQL:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
export DATABASE_URL=postgresql+asyncpg://booking:booking-dev@localhost:5432/booking
export CALENDAR_BASE_URL=http://localhost:9000
.venv/bin/alembic upgrade head          # схема с нуля на пустой базе
.venv/bin/python -m src.seed            # сид alice/bob/admin (или при старте приложения)
.venv/bin/uvicorn stub_calendar.main:app --port 9000   # заглушка календаря
.venv/bin/uvicorn src.main:app --port 8000
```

## Тесты

Собственные тесты (без сети; календарь замокирован, база — SQLite):

```bash
.venv/bin/pytest -q
```

Приёмочные тесты из комплекта (нужны поднятые сервис и заглушка календаря):

```bash
docker compose up -d
BASE_URL=http://localhost:8000/api/v1 \
CALENDAR_STUB_URL=http://localhost:9000 \
.venv/bin/pytest tests/acceptance/test_contract.py \
                tests/acceptance/test_rules.py \
                tests/acceptance/test_hard.py -v
```

## Настройки

Всё — через переменные окружения (`src/config.py`, pydantic-settings),
пример — `.env.example`. Главные:

| Переменная | Смысл |
|---|---|
| `DATABASE_URL` | URL PostgreSQL (`postgresql+asyncpg://...`) |
| `CALENDAR_BASE_URL` | Базовый адрес производственного календаря |
| `AUTH_SECRET_KEY` | Секрет подписи токенов |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Креды базы для compose |
| `SEED_ALICE_PASSWORD` и др. | Пароли сид-пользователей |

## Структура репозитория

```
src/          приложение (routers → services → repositories, clients, domain)
alembic/      миграции: 0001 ядро (+EXCLUDE-ограничение), 0002 оборудование
stub_calendar/ заглушка производственного календаря для тестов/compose
tests/        acceptance/ — приёмочные тесты комплекта; test_calendar_client.py
              и test_own_integration.py — собственные тесты проекта
openapi.yaml  контракт ядра + расширение «оборудование» (аддитивно)
DECISIONS.md  вопросы к заказчику, журнал решений, упрощения
```
