# GeoRadar — экологический мониторинг

[![CI](https://github.com/wittiden/GeoRadar/actions/workflows/ci.yml/badge.svg)](https://github.com/wittiden/GeoRadar/actions/workflows/ci.yml)

Сервис собирает данные радиационного и экологического мониторинга с двух
источников, привязывает их к координатам, накапливает историю и отдаёт через
HTTP API. Поддерживает загрузку новых данных из CSV и выгрузку выбранных
измерений в CSV. Веб-интерфейс показывает карту станций, измерения и источники, поддерживает фильтры и экспорт CSV.

Источники:

| Код | Источник | Что собираем | Координаты |
|---|---|---|---|
| `rad_rss` | [rad.org.by/monitoring/radiation.html](https://rad.org.by/monitoring/radiation.html) | мощность дозы гамма-излучения, 43 поста | карт-виджет сайта + офлайн-справочник |
| `rad_air_rss` | [rad.org.by/monitoring/air.html](https://rad.org.by/monitoring/air.html) | воздух, 16 постов, доли ПДК | карт-виджет сайта + офлайн-справочник |
| `rad_ikav_rss` | [rad.org.by/monitoring/air.html](https://rad.org.by/monitoring/air.html) | индекс качества воздуха, 15 постов | карт-виджет сайта + офлайн-справочник |
| `rad_water_rss` | [rad.org.by/monitoring/aqua.html](https://rad.org.by/monitoring/aqua.html) | классы качества поверхностных вод, 197 пунктов | карт-виджет сайта + офлайн-справочник |
| `orsha_ecokarta` | [orsha-ecokarta.gov.by](https://orsha-ecokarta.gov.by/) | посты воздуха, предприятия, суточные концентрации, выбросы | `field_geolocation` из API |
| `upload` | CSV пользователя | любые измерения в формате контракта | из файла |

## Стек

- Python 3.12, FastAPI, Starlette, Uvicorn
- Pydantic v2, pydantic-settings
- SQLAlchemy 2, Alembic, PostgreSQL 16, psycopg 3
- Celery 5, Redis 7, Celery Beat, Flower
- httpx, lxml, pandas, rapidfuzz
- Prometheus (`prometheus-client`), JSON-логи
- pytest, ruff, Testcontainers, Docker Compose

## Быстрый старт

```bash
# Linux/macOS
cp .env.example .env
docker compose up -d --build

# Windows PowerShell, если не работает cp:
# Copy-Item .env.example .env
# docker compose up -d --build
```

Что произойдёт:

1. `db` и `redis` поднимутся с healthcheck.
2. `migrate` применит миграции Alembic.
3. `bootstrap` соберёт источники, по которым ещё нет измерений (при первом
   запуске — все). Это разовая операция; при повторном `up` она пропускается.
4. `api`, `worker`, `beat` и `flower` запустятся постоянно.

Адреса:

| Сервис | Адрес |
|---|---|
| Веб-интерфейс | http://localhost:8000/monitor/ |
| Swagger | http://localhost:8000/docs |
| ReDoc | http://localhost:8000/redoc |
| OpenAPI | http://localhost:8000/openapi.json |
| Метрики Prometheus | http://localhost:8000/metrics |
| Flower (Celery) | http://localhost:5555/flower (по умолчанию `admin:admin`) |
| pgAdmin | http://localhost:5050 (`admin@example.com` / `admin`) |
| PostgreSQL | `localhost:5432`, БД `eco`, пользователь `eco` |
| Redis | `localhost:6379` |

Порты и пароли меняются в `.env` (см. `.env.example`).
По умолчанию порты опубликованы только на `127.0.0.1` (`BIND_ADDRESS`).
Полный сброс данных: `docker compose down -v` (удаляет БД, Redis и pgAdmin).

Если меняете `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB`, обновите
`DATABASE_URL` и `docker/pgadmin/servers.json` — иначе
`migrate` не подключится. `pg_trgm` создаётся миграцией `0002`; для managed
PostgreSQL пользователь должен иметь право `CREATE EXTENSION`.

Проверка:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/api/v1/stats
curl "http://localhost:8000/api/v1/measurements?limit=5"
```

Ручной сбор:

```bash
docker compose exec api python -m app.cli collect rad_rss
docker compose exec api python -m app.cli collect orsha_ecokarta
docker compose exec api python -m app.cli collect all
docker compose exec api python -m app.cli stats
```

Или через API:

```bash
# синхронно, ждёт завершения
curl -X POST "http://localhost:8000/api/v1/sources/orsha_ecokarta/collect?sync=true"

# асинхронно через Celery; вернёт task_id
curl -X POST "http://localhost:8000/api/v1/sources/rad_rss/collect"
curl "http://localhost:8000/api/v1/tasks/<task_id>"
```

## Геопривязка

- **rad.org.by.** В RSS координат нет. Сайт отдаёт их в карт-виджетах
  `/function/rad-map?ln=ru`, `/function/air-map?ln=ru`, `/function/air-ikv`,
  `/function/water-data?view=min`. Адаптер забирает координаты оттуда и
  сохраняет `geo_quality=source`. Виджеты иногда отдают пустой ответ, поэтому
  есть до 6 повторов и офлайн-справочник `app/sources/seed/*.json` (снимок
  координат на 2026-12-09). Обновить справочник: `uv run python scripts/build_rad_seeds.py`.
- **orsha-ecokarta.** Координаты приходят строкой `Широта: ... Долгота: ...`
  в поле `field_geolocation`; сохраняются как `geo_quality=source`.
- **CSV.** Координаты `lat`, `lon` обязательны в файле; по умолчанию
  сохраняются как `geo_quality=manual` (защита от перезаписи автосбором).
  Значение можно задать колонкой `geo_quality`.
- Если координат нет и восстановить их нельзя, строка **не** получает
  выдуманную точку: она попадает в отчёт об ошибках запуска.

В API и GeoJSON координаты всегда `[lon, lat]` (порядок GeoJSON), в CSV —
отдельные колонки `lat`, `lon`.

## API

Полная схема — `/docs`. Основные ручки:

### Источники и сбор

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/api/v1/sources` | источники, объём данных, последний запуск |
| `GET` | `/api/v1/sources/{code}` | один источник |
| `POST` | `/api/v1/sources/{code}/collect` | сбор источника; `sync=true` — ждать, иначе Celery |
| `POST` | `/api/v1/sources/collect` | собрать все автособираемые источники |
| `GET` | `/api/v1/tasks/{task_id}` | статус Celery-задачи |
| `GET` | `/api/v1/runs` | история запусков сбора |
| `GET` | `/api/v1/parameters` | справочник параметров |
| `GET` | `/api/v1/stats` | сводная статистика |
| `GET` | `/api/v1/meta` | самоописание: колонки CSV, перечисления, лимиты |

### Данные

| Метод | Путь | Назначение |
|---|---|---|
| `GET` | `/api/v1/stations` | станции; фильтры `source`, `kind`, `bbox`, `q`, `parameter` |
| `GET` | `/api/v1/stations/geojson` | FeatureCollection для карты |
| `GET` | `/api/v1/stations/{id}` | одна станция |
| `GET` | `/api/v1/measurements` | измерения; фильтры и пагинация |
| `GET` | `/api/v1/measurements/{id}` | измерение с исходным `raw` |
| `GET` | `/api/v1/snapshots` | сырые снимки ответов источников |
| `GET` | `/api/v1/snapshots/{id}/raw` | распакованный сырой ответ |

Фильтры измерений: `source`, `station_id`, `parameter`, `kind`, `sub_point`,
`date_from`, `date_to`, `q`, `bbox`, `period_kind`, `unit`, `upload_id`, `ids`.
Списки принимают несколько значений: `?parameter=air_co&parameter=air_no2`.
Даты без часового пояса считаются минскими. `date_to` без времени включает весь
день. В ответах время — `Europe/Minsk` (`+03:00`).

### Выгрузка CSV

```bash
# все измерения радиации, разделитель ; и BOM для Excel
curl -o rad.csv "http://localhost:8000/api/v1/measurements/export.csv?source=rad_rss&delimiter=%3B&bom=true"

# выбор по параметрам и датам
curl -o air.csv "http://localhost:8000/api/v1/measurements/export.csv?parameter=air_co&date_from=2026-12-01&date_to=2026-12-09"

# только выбранные измерения по id
curl -o selected.csv "http://localhost:8000/api/v1/measurements/export.csv?ids=1&ids=2&ids=3"

# подмножество колонок
curl -o small.csv "http://localhost:8000/api/v1/measurements/export.csv?columns=source&columns=station_name&columns=value"
```

Алиас: `GET /api/v1/export/measurements.csv` с теми же параметрами.
Есть и `POST /api/v1/measurements/export` с JSON-телом (удобно для длинного
списка `ids` или выбора колонок):

```json
{
  "source": ["orsha_ecokarta"],
  "parameter": ["air_co", "air_no2"],
  "date_from": "2026-12-01T00:00:00+03:00",
  "columns": ["source", "station_name", "parameter", "value", "unit", "measured_at"],
  "delimiter": ";",
  "bom": true
}
```

Заголовки ответа: `X-Total-Count`, `X-Row-Count`, `X-Truncated`.
Лимит по умолчанию — 100 000 строк, максимум — `EXPORT_MAX_ROWS` (1 000 000).

### Загрузка CSV

```bash
# шаблон со всеми колонками (в нём одна строка-пример — удалите её)
curl -o template.csv http://localhost:8000/api/v1/uploads/template.csv

# загрузка
curl -X POST http://localhost:8000/api/v1/uploads/csv \
  -F "file=@my_data.csv"

# история и отчёт об ошибках
curl http://localhost:8000/api/v1/uploads
curl -o errors.csv http://localhost:8000/api/v1/uploads/1/errors.csv
```

Формат — тот же, что у выгрузки, поэтому файл можно выгрузить, поправить и
загрузить обратно. Поддерживаются `,`, `;`, табуляция и `|`, UTF-8/BOM,
десятичная запятая. Дубликаты не создаются; изменившиеся значения обновляются.
Данные, загруженные пользователем, имеют приоритет над автосбором: автосбор не
перезаписывает исправления.

Колонки CSV (порядок по умолчанию):

```text
source,station_external_id,station_name,station_kind,station_address,lat,lon,
parameter,value,unit,measured_at,period_kind,pdk,sub_point,sub_point_name,
source_url,parameter_name,value_qualifier,geo_quality
```

Обязательные: `source, station_external_id, station_name, lat, lon, parameter,
value, unit, measured_at`. Пустые необязательные колонки заменяются значениями
по умолчанию. `value_qualifier`: `eq`, `lt`, `le`, `gt`, `ge` (например,
`lt` для `<0.01`). `geo_quality` при загрузке по умолчанию `manual` — координаты
пользователя не затираются автосбором; выгруженный файл сохраняет исходное
значение (`source`/`geocoded`/`manual`).

## Расписание

Celery Beat собирает источники автоматически:

| Источник | Переменная | По умолчанию |
|---|---|---|
| rad_rss, rad_air_rss, rad_ikav_rss | `RAD_COLLECT_INTERVAL_MINUTES` | 60 мин |
| rad_water_rss | `WATER_COLLECT_INTERVAL_MINUTES` | 1440 мин |
| orsha_ecokarta | `ORSHA_COLLECT_INTERVAL_MINUTES` | 360 мин |

Расписание задаётся в `app/worker/celery_app.py`; интервалы читаются из
настроек при старте beat. После изменения — `docker compose up -d --build beat worker`.

## Архитектура

```text
rad.org.by RSS + карт-виджеты ─┐
orsha-ecokarta JSON API ───────┤
CSV пользователя ──────────────┴─► адаптеры (app/sources)
                                      │ SourceData: stations + measurements
                                      ▼
                              ingest (app/services/ingest.py)
                                      │ upsert станций/параметров/измерений
                                      ▼
                                 PostgreSQL
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                 ▼
              FastAPI API       Celery worker      CSV export
              (чтение, CSV)     (сбор, beat)       (pandas)
```

Сырые ответы источников сохраняются в `source_snapshots` (gzip) — это страховка
на случай, если источник изменит формат, и способ увидеть исходные данные.
Каждый запуск сбора пишется в `collection_runs` с counts и ошибками.

## Данные и модель

- `stations` — станция/пост/предприятие/пункт наблюдений; уникальна по
  `(source, external_id)`.
- `parameters` — справочник показателей; новые параметры создаются
  автоматически, единица по умолчанию хранится здесь.
- `measurements` — измерение; уникально по
  `(station_id, parameter, sub_point, measured_at)`. Единица хранится и в
  измерении, потому что источник может отдавать один показатель в разных
  единицах.
- `uploads` — история CSV-загрузок.
- `collection_runs` — аудит автосбора.
- `source_snapshots` — сырые ответы (gzip).

Подробный контракт: [`docs/data-contract.md`](docs/data-contract.md).

Веб-интерфейс использует контур Беларуси из [Natural Earth 1:110m](https://github.com/datasets/geo-boundaries-world-110m).
Правила проектирования интерфейса и источники исследования собраны в [скилле frontend-without-cliches](.agents/skills/frontend-without-cliches/SKILL.md).

## CI

GitHub Actions: [`.github/workflows/ci.yml`](.github/workflows/ci.yml). Запускается
на `push` в `main`, на pull request и вручную (`workflow_dispatch`).

| Job | Что проверяет |
|---|---|
| `lint` | `uv lock --check`, `ruff check`, `compileall` |
| `tests` | unit + интеграционные тесты; PostgreSQL 16 поднимается Testcontainers |
| `docker` | `docker compose config`, сборка образов, миграции, `/ready`, CLI `collect demo`, async Celery, API smoke, очистка |

Docker-job поднимает только `db`, `redis`, `migrate`, `api` — без обращения к
внешним источникам, поэтому CI не зависит от доступности rad.org.by и
orsha-ecokarta.gov.by.

## Тесты

```bash
# все тесты; PostgreSQL для интеграционных поднимается Testcontainers
uv run pytest -q

# только unit-тесты, без Docker/Testcontainers
uv run pytest -q -m "not integration"

# линтер
uv run ruff check .

# проверка lockfile и compose
uv lock --check
docker compose config --quiet
```

`.python-version` фиксирует Python 3.12 — тот же, что в Docker-образе.
`uv run` при необходимости скачает его автоматически.

Интеграционные тесты не используют `docker-compose` и не требуют внешней БД:
fixture `postgres_container` через Testcontainers поднимает
`postgres:16-alpine` на случайном порту, создаёт `eco_test`, применяет схему
и останавливает контейнер после сессии. Нужен только запущенный Docker
(на Windows — Docker Desktop). Если Docker недоступен локально, integration-
тесты помечаются `skip`; в CI (`CI=true`) отсутствие Testcontainers — ошибка.

## Настройки

Все переменные — в `.env.example`. Основные:

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://eco:eco@db:5432/eco` | подключение к БД |
| `REDIS_URL` | `redis://redis:6379/0` | broker/result backend Celery |
| `ORSHA_VERIFY_TLS` | `false` | у orsha-ecokarta.gov.by просрочен сертификат |
| `STORE_RAW_SNAPSHOTS` | `true` | хранить gzip-снимки ответов |
| `MAX_UPLOAD_MB` | `50` | лимит CSV |
| `EXPORT_MAX_ROWS` | `1000000` | лимит выгрузки |
| `API_KEY` | пусто | если задан, POST-ручки требуют `X-API-Key` |
| `CORS_ORIGINS` | `*` | origins для внешних клиентов |

## Ограничения и важные оговорки

- **История rad.org.by.** RSS отдаёт только текущий срез; история начинается с
  первого запуска сервиса. У orsha-ecokarta история есть в API, поэтому при
  первом сборе загружаются данные с 2020 года.
- **Сертификат orsha-ecokarta.** На 2026-12-09 сертификат сайта просрочен.
  Поэтому `ORSHA_VERIFY_TLS=false`; после починки сертификата поставьте `true`.
- **Нестабильные виджеты rad.org.by.** Иногда отдают пустой массив (`null`).
  Адаптеры повторяют запрос и используют офлайн-справочник координат. Новый
  пост, которого нет в seed, пропускается с ошибкой до следующего успешного
  получения карты (или обновления seed скриптом).
- **Старые записи orsha без координат.** У части записей выбросов 2020–2021
  годов `field_geo_point` пуст, а предприятие отсутствует в текущем справочнике.
  Они пропускаются с ошибкой в `collection_runs.errors`; выдуманные координаты
  не подставляются. Привязка по названию идёт только к промышленным площадкам.
- **`orsha-ap-substances`.** Разрешённые валовые выбросы без периода не
  разворачиваются в измерения; набор хранится как сырой снимок
  (`GET /api/v1/snapshots/{id}/raw`) и не удаляется ретеншеном.
- **Единицы.** У одного параметра могут быть измерения в разных единицах
  (например, `мг/м3` и `мкг/м3`); единица хранится в каждом измерении. При
  анализе учитывайте колонку `unit`.
- **Авторизация.** По умолчанию API открыт (`ENVIRONMENT=development`).
  Для публичного развёртывания поставьте `ENVIRONMENT=production`, задайте
  `API_KEY`, ограничьте `CORS_ORIGINS` и при необходимости `BIND_ADDRESS=0.0.0.0`.
  При старте в production без `API_KEY` в лог пишется предупреждение.
- **pgAdmin.** `servers.json` импортируется только при первом создании
  `pgadmin_data`; на существующем volume сервер добавьте вручную. Пароль БД
  вводится при первом подключении.
- **Атрибуция rad.org.by.** При использовании данных указывайте ссылку на
  rad.org.by; в `source_url` она уже сохранена.

## Структура

```text
app/
  main.py                 сборка FastAPI, middleware, метрики
  cli.py                  collect/bootstrap/stats/prune-snapshots
  contract.py             контракт данных, парсеры, CSV-колонки
  models.py               ORM-модели
  core/                   config, db, logging, metrics
  api/                    deps, middleware, schemas, routers/
  services/
    ingest.py             upsert станций/параметров/измерений
    collections.py        аудит запусков, снимки, метрики
    csv_io.py             импорт/экспорт CSV
    filters.py            фильтры выборок
    snapshots.py          gzip-снимки источников
  sources/
    base.py               HTTP, XML/JSON, повторы, снимки
    rad.py                rad.org.by: радиация, воздух, ИКАВ, вода
    orsha.py              orsha-ecokarta
    demo.py               синтетика для smoke-тестов
    registry.py           реестр адаптеров
    seed/                 офлайн-координаты постов
  worker/                 Celery app, tasks, beat
alembic/                  миграции
docs/data-contract.md     подробный контракт
scripts/build_rad_seeds.py обновление координат rad.org.by
tests/                    unit + интеграционные тесты
```

## Добавить новый источник

1. Создайте класс-наследник `BaseAdapter` в `app/sources/`.
2. Заполните `code`, `title`, `url`, `datasets`, `schedule_minutes`.
3. Реализуйте `fetch() -> SourceData` (станции + измерения).
4. Добавьте класс в `REGISTRY` и, если нужно, в `AUTO_COLLECT` в
   `app/sources/registry.py`.
5. Добавьте набор параметров в миграцию или положитесь на автосоздание.
6. Напишите тест с `httpx.MockTransport` по образцу `tests/test_sources.py`.

Подробности — в [`docs/data-contract.md`](docs/data-contract.md).
