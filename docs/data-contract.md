# Контракт данных

Единый формат измерений для всех источников, CSV-загрузки и выгрузки.
Код-версия контракта: `app/contract.py`. Если документ и код расходятся,
прав код.

Состояние источников проверено 2026-12-09. Сайты могут меняться, поэтому
адаптеры валидируют ответы, повторяют запросы и логируют расхождения; сырые
ответы сохраняются в `source_snapshots`.

## 1. Источники

| `source` | Что отдаёт | Откуда | Периодичность | Координаты |
|---|---|---|---|---|
| `rad_rss` | мощность дозы гамма-излучения, 43 поста | `https://rad.org.by/radiation.xml` + `/function/rad-map?ln=ru` | раз в сутки; при превышении порога — раз в час | карт-виджет, `geo_quality=source` |
| `rad_air_rss` | воздух, 16 постов, доли ПДК | `https://rad.org.by/rss-air-avto.xml` + `/function/air-map?ln=ru` | непрерывно; ТЧ за предыдущие сутки | карт-виджет |
| `rad_ikav_rss` | ИКАВ, 15 постов | `https://rad.org.by/rss-air-ikv.xml` + `/function/air-ikv` | ежечасно | карт-виджет |
| `rad_water_rss` | классы качества поверхностных вод, 197 пунктов | `https://rad.org.by/rss-water.xml` + `/function/water-data?view=min` | раз в год | карт-виджет |
| `orsha_ecokarta` | воздух (3 поста), предприятия (84), суточные концентрации, выбросы | `https://orsha-ecokarta.gov.by/api/*` | сутки / месяц / квартал / год | `field_geolocation` |
| `upload` | данные пользователя | CSV | любая | из файла |

Материалы rad.org.by разрешено использовать только со ссылкой на сайт.
Поэтому у всех измерений `rad_*` заполнен `source_url`.

## 2. Модель

Три сущности: **станция**, **параметр**, **измерение**. Плюс служебные
`uploads`, `collection_runs`, `source_snapshots`.

### Станция (`StationIn`)

| Поле | Тип | Обяз. | Описание |
|---|---|---|---|
| `source` | str | да | код источника |
| `external_id` | str | да | id в источнике; уникален вместе с `source` |
| `name` | str | да | название; пробелы нормализуются |
| `kind` | enum | нет | `air_post`, `industrial_site`, `radiation_post`, `water_post`, `soil_point`, `other` |
| `address` | str | нет | адрес |
| `lat` | float | да | WGS84, 51.0–56.5 |
| `lon` | float | да | WGS84, 23.0–33.0 |
| `geo_quality` | enum | да | `source`, `geocoded`, `manual` |

Станция уникальна по `(source, external_id)`. Один физический пост в разных
источниках — разные станции; автоматической склейки нет.

Правило обновления: координаты с более высоким приоритетом
(`manual` > `source` > `geocoded`) не затираются низким. Поэтому ручная
правка координат в БД переживает следующий автосбор.

### Измерение (`MeasurementIn`)

| Поле | Тип | Обяз. | Описание |
|---|---|---|---|
| `station` | StationIn | да | станция |
| `parameter` | str | да | код из справочника, `[a-z0-9_]+` |
| `parameter_name` | str | нет | имя, если параметра ещё нет |
| `value` | Decimal | да | число, без NaN/Infinity |
| `unit` | str | да | фактическая единица измерения |
| `measured_at` | datetime | да | **начало** периода, в БД UTC |
| `period_kind` | enum | нет | `instant`, `day`, `month`, `quarter`, `year` |
| `pdk` | Decimal | нет | ПДК/норматив как в источнике |
| `value_qualifier` | enum | нет | `eq`, `lt`, `le`, `gt`, `ge` |
| `sub_point` | str | нет | доп. ключ ряда (напр. номер источника выбросов) |
| `sub_point_name` | str | нет | человекочитаемое имя `sub_point` |
| `source_url` | str | нет | ссылка на источник |
| `raw` | object | нет | исходная запись для отладки |

Уникальность: `(station_id, parameter, sub_point, measured_at)`.
Повторная загрузка дублей не создаёт. Если значение изменилось, строка
обновляется. Пользовательские загрузки (`upload_id != NULL`) имеют приоритет:
автосбор не перезаписывает исправления.

Если в одной пачке источника встретились два ряда с одним ключом, но разными
значениями, остаётся последний, а конфликт попадает в `IngestResult.conflicts`
и `collection_runs.errors` — молчаливой потери нет.

### Единицы

Единица хранится у измерения, а у параметра есть единица по умолчанию.
Причина: orsha отдаёт один и тот же показатель в `мкг/м3` и `мг/м3`,
выбросы — в `мг/дм3` и `мг/м3`. Конвертация «на глаз» исказила бы данные,
поэтому единица сохраняется как в источнике (после нормализации написания).

Канонические единицы: `uSv/h`, `ug/m3`, `mg/m3`, `mg/dm3`, `pdk_ratio`,
`class`, `Bq/m3`, `mg/l`. Неизвестная единица не роняет загрузку: параметр
создаётся с ней, а строка сохраняется.

### Периоды

- `instant` — момент (радиация, газы, ИКАВ);
- `day` — сутки (orsha воздух, ТЧ rad.org.by);
- `month` — месяц (orsha выбросы);
- `quarter` — квартал (orsha выбросы);
- `year` — год (классы воды).

`measured_at` — начало периода в `Europe/Minsk`, затем переводится в UTC.
В API и CSV время выводится в Минске (`+03:00`).

## 3. Справочник параметров

Стартовый набор создаётся миграциями `0001`–`0004`. Новые параметры
создаются автоматически при ingest.

| Код | Что это | Единица |
|---|---|---|
| `gamma_dose_rate` | мощность дозы гамма-излучения | `uSv/h` |
| `air_so2_pdk` | серы диоксид, доли ПДК | `pdk_ratio` |
| `air_co_pdk` | углерод оксид, доли ПДК | `pdk_ratio` |
| `air_no2_pdk` | азота диоксид, доли ПДК | `pdk_ratio` |
| `air_no_pdk` | азота оксид, доли ПДК | `pdk_ratio` |
| `air_o3_pdk` | приземный озон, доли ПДК | `pdk_ratio` |
| `air_pm10_pdk` | ТЧ-10, доли ПДК за предыдущие сутки | `pdk_ratio` |
| `air_pm25_pdk` | ТЧ-2,5, доли ПДК за предыдущие сутки | `pdk_ratio` |
| `air_o_xylene` | О-ксилол | `ug/m3` |
| `ikav_no2`, `ikav_co`, `ikav_so2`, `ikav_o3` | ИКАВ по веществу | `class` |
| `water_class_bio`, `water_class_chem` | класс качества воды | `class` |
| `air_pm_total`, `air_co`, `air_no2`, `air_so2`, `air_formaldehyde` | воздух orsha | `ug/m3` |
| `emis_pm_total`, `emis_co`, `emis_no2` | выбросы orsha | `mg/dm3` |

Неизвестные значения не отбрасываются:
- orsha воздух: `air_p<pollutant_id>`;
- orsha выбросы: `emis_p<substance_id>`;
- rad.org.by воздух: `rad_air_ing<N>`;
- остальное: код передаёт адаптер.

## 4. Маппинг источников

### 4.1 rad.org.by: радиация (`rad_rss`)

- RSS: `https://rad.org.by/radiation.xml`; 43 `<item>`.
- `station.external_id` и `name` — нормализованный `<title>`.
- `parameter` — `gamma_dose_rate`; `value` — `<rad>`; `unit` — `uSv/h`.
- `measured_at` — `<pubDate>`; `period_kind=instant`.
- Координаты — из `var posts` карт-виджета `?ln=ru`; fallback — seed.
- Если RSS пуст, а карта содержит значения, срез собирается с карты.

### 4.2 rad.org.by: воздух (`rad_air_rss`)

- RSS `rss-air-avto.xml`; 16 постов.
- В `<item>` числовые теги `ingN`; `split_value_unit()` разбирает
  `0.03 ПДК`, `<0.01 мкг/м3` и т.п.
- Маппинг: `ing2`→`air_so2_pdk`, `ing4`→`air_co_pdk`,
  `ing5`→`air_no2_pdk`, `ing6`→`air_no_pdk`, `ing7`→`air_o3_pdk`,
  `ing200`→`air_pm10_pdk`, `ing203`→`air_pm25_pdk`,
  `ing46`→`air_o_xylene`. Неизвестный тег → `rad_air_ing<N>`.
- ТЧ (`ing200`, `ing203`) относятся к **предыдущим суткам**:
  `measured_at` = начало предыдущего дня, `period_kind=day`.
- Координаты — карта `air-map`; при пустой карте RSS сопоставляется с seed
  по `rss_title` (fuzzy fallback).

### 4.3 rad.org.by: ИКАВ (`rad_ikav_rss`)

- RSS `rss-air-ikv.xml`; 15 постов.
- Теги `NO2`, `CO`, `SO2`, `O3` — целые классы; параметры `ikav_*`;
  `unit=class`; `period_kind=instant`.
- Координаты — `air-ikv`; fallback — seed.

### 4.4 rad.org.by: вода (`rad_water_rss`)

- `rss-water.xml` + `water-data?view=min`; 197 пунктов.
- `station.external_id` = `id_post` (он же `guid` RSS).
- `name` = «адрес, водоём»; `kind=water_post`.
- **Значения берутся из RSS**, координаты — из карты или seed. Если в RSS
  есть только `bio`, а карта доступна, `chem` добирается из карты.
- `bio`, `chem` — числовые классы 1–5; `period_kind=year`,
  `measured_at` = 1 января года отчёта.
- Если RSS пуст, а карта содержит свежие значения, используется карта, а запуск
  помечается `partial`. Seed сам по себе значениями не считается (только
  координаты), чтобы не выдавать старый срез за новый.
- Качественные подписи (`хорошее`, `удовлетворительное`) преобразуются в
  классы 1–5.

### 4.5 orsha-ecokarta (`orsha_ecokarta`)

Все ответы — `{"nodes": [{"node": {...}}, ...]}`.

Справочники станций: `monitoring_aa_orsha` (воздух),
`ala_place`, `lca_place`, `saemission-orsha`, `ac_air_place`
(промышленные объекты). `external_id` = `Nid`, координаты из
`field_geolocation`, `address` = `nothing`.

Воздух — `monitoring_aas_orsha`:
- одна запись = один пост за сутки, внутри `php` (JSON-строка) несколько
  веществ;
- `field_period` разбирается `parse_ru_period()`;
- параметр по `field_pollutant_id` (10, 2, 12, 4, 13);
- значение `field_average_concentration`, ПДК `field_pdk`,
  единица `field_units_referencee`.

Выбросы — `ac_air_place_substances`:
- `field_period` — месяц/квартал/год;
- `sub_point` = `field_source`, `sub_point_name` = `title_2`;
- параметр по `field_name_of_substance_id` (10, 201, 84 — известные,
  остальные автосоздаются);
- значение `field_actul_value` (опечатка источника), ПДК `field_pdk`.

Старые записи с пустым `field_geo_point` привязываются к предприятию по
`title_1` только при уверенном fuzzy-совпадении (порог 88). Если привязки нет,
запись пропускается и попадает в ошибки запуска.

`orsha-ap-substances` — разрешённые валовые выбросы, без периода. В измерения
не разворачивается, но сохраняется в `source_snapshots` (сырые данные) и
исключён из ретеншена: это единственная копия набора. Доступен через
`GET /api/v1/snapshots/{id}/raw`.

Если у старой записи нет `field_geo_point`, привязка идёт только к
промышленным площадкам (`industrial_site`) и только при уверенном совпадении
названия; пост воздуха «№1» не может стать станцией предприятия.

## 5. CSV

Один формат в обе стороны. UTF-8 (можно BOM), разделитель `,`, `;`, tab или
`|`, десятичный разделитель — точка или запятая при импорте.

Колонки (порядок по умолчанию):

```text
source,station_external_id,station_name,station_kind,station_address,lat,lon,
parameter,value,unit,measured_at,period_kind,pdk,sub_point,sub_point_name,
source_url,parameter_name,value_qualifier,geo_quality
```

Обязательные: `source, station_external_id, station_name, lat, lon, parameter,
value, unit, measured_at`.

Правила:
- пустая необязательная ячейка = значение по умолчанию;
- `station_kind` по умолчанию `other`, `period_kind` — `instant`,
  `value_qualifier` — `eq`, `geo_quality` — `manual` (координаты пользователя
  защищены от перезаписи автосбором);
- `source` можно не заполнять — подставится `upload`;
- координаты — десятичные градусы, `lat` 51–56.5, `lon` 23–33;
- даты — ISO 8601 или `09.12.2026 12:00` (без пояса = Минск);
- дубликаты не создаются, изменившиеся значения обновляются;
- пользовательские данные приоритетнее автосбора;
- ошибки строк не роняют всю загрузку: они возвращаются в `errors` и доступны
  как CSV `/api/v1/uploads/{id}/errors.csv`.

Пример:

```csv
source,station_external_id,station_name,lat,lon,parameter,value,unit,measured_at
rad_rss,Брагин,Брагин,51.796667,30.2475,gamma_dose_rate,0.38,uSv/h,2026-12-09T09:00:00+03:00
```

## 6. Схема БД

```sql
CREATE TABLE stations (
  id           BIGSERIAL PRIMARY KEY,
  source       TEXT NOT NULL,
  external_id  TEXT NOT NULL,
  name         TEXT NOT NULL,
  kind         TEXT NOT NULL DEFAULT 'other',
  address      TEXT,
  lat          DOUBLE PRECISION NOT NULL,
  lon          DOUBLE PRECISION NOT NULL,
  geo_quality  TEXT NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (source, external_id)
);

CREATE TABLE parameters (
  code        TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  unit        TEXT NOT NULL,
  category    TEXT NOT NULL DEFAULT 'other',
  description TEXT
);

CREATE TABLE measurements (
  id              BIGSERIAL PRIMARY KEY,
  station_id      BIGINT NOT NULL REFERENCES stations(id),
  parameter       TEXT NOT NULL REFERENCES parameters(code),
  unit            TEXT NOT NULL DEFAULT '',
  sub_point       TEXT NOT NULL DEFAULT '',
  sub_point_name  TEXT,
  value           NUMERIC NOT NULL,
  pdk             NUMERIC,
  value_qualifier TEXT NOT NULL DEFAULT 'eq',
  period_kind     TEXT NOT NULL DEFAULT 'instant',
  measured_at     TIMESTAMPTZ NOT NULL,
  fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  source_url      TEXT,
  upload_id       BIGINT REFERENCES uploads(id),
  raw             JSONB,
  UNIQUE (station_id, parameter, sub_point, measured_at)
);

CREATE TABLE uploads (...);
CREATE TABLE collection_runs (...);
CREATE TABLE source_snapshots (
  id, source, dataset, url, fetched_at, sha256, size_bytes,
  item_count, payload BYTEA, last_seen_at, seen_count,
  UNIQUE (source, dataset, sha256)
);
```

Вставка измерений: `INSERT ... ON CONFLICT (station_id, parameter, sub_point,
measured_at) DO UPDATE ...` с условием «значение изменилось» и приоритетом
`upload_id`. Дубли внутри одной пачки дедуплицируются до INSERT.

## 7. Интерфейс адаптера

```python
class BaseAdapter:
    code: str
    title: str
    url: str
    description: str
    datasets: tuple[str, ...]
    schedule_minutes: int

    def fetch(self) -> SourceData: ...
```

`SourceData`:

```python
@dataclass
class SourceData:
    measurements: list[MeasurementIn]
    stations: list[StationIn]
    errors: list[str]
```

Адаптер не знает про БД и планировщик. Он получает `snapshot_sink` для
сохранения сырых ответов и возвращает станции + измерения. Запись в БД делает
`app/services/ingest.py`.

## 8. Расписание и аудит

- Celery Beat: радиация/воздух/ИКАВ — 60 мин, вода — 1440 мин, orsha — 360 мин.
- Каждый запуск: `collection_runs` (trigger, status, counts, duration, errors).
- Сырые ответы: `source_snapshots` (gzip, дедупликация по SHA-256).
- `GET /api/v1/runs` — история; `GET /api/v1/snapshots/{id}/raw` — сырой ответ.
- `python -m app.cli bootstrap` — собрать только те источники, по которым ещё
  нет измерений (используется one-shot сервисом `bootstrap` в compose).
- `python -m app.cli prune-snapshots --days 365` — очистка старых снимков.

## 9. Ограничения

- RSS rad.org.by не отдаёт историю: она накапливается с первого запуска.
- Виджеты rad.org.by периодически отдают пустой ответ; есть повторы и seed.
- Просроченный TLS-сертификат orsha-ecokarta: `ORSHA_VERIFY_TLS=false` по
  умолчанию. После исправления сертификата поставьте `true`.
- 14 старых записей выбросов orsha без координат и без совпадения предприятия
  пропускаются с ошибкой; выдуманные координаты не подставляются.
- Единицы у одного параметра могут различаться; анализируйте колонку `unit`.
- `orsha-ap-substances` сохраняется только как сырой снимок: у записей нет
  периода, и они не являются измерениями.
- API по умолчанию без авторизации; для публичного доступа задайте `API_KEY`.
