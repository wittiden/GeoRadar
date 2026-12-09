"""Единый контракт данных для ВСЕХ источников, CSV-загрузки и выгрузки.

Инварианты:
* `measured_at` — начало периода измерения, всегда aware UTC после валидации;
* координаты — WGS84, порядок строго ``lat, lon``;
* значение — Decimal, без NaN/Infinity;
* единица измерения хранится у измерения (у параметра есть единица по умолчанию),
  потому что источник может отдавать один и тот же показатель в разных единицах;
* неизвестная единица не повод терять строку: адаптер приводит её к канонической,
  если преобразование однозначно, иначе сохраняет как есть.

Документация: docs/data-contract.md.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from zoneinfo import ZoneInfo

from dateutil import parser as date_parser
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MINSK = ZoneInfo("Europe/Minsk")

# Грубый bbox Беларуси с запасом. Нужен, чтобы ловить перепутанные lat/lon.
LAT_MIN, LAT_MAX = 51.0, 56.5
LON_MIN, LON_MAX = 23.0, 33.0

# Коды источников.
SOURCE_RAD = "rad_rss"
SOURCE_RAD_AIR = "rad_air_rss"
SOURCE_RAD_IKAV = "rad_ikav_rss"
SOURCE_RAD_WATER = "rad_water_rss"
SOURCE_ORSHA = "orsha_ecokarta"
SOURCE_UPLOAD = "upload"


class GeoQuality(str, Enum):
    source = "source"      # координаты пришли из самого источника (карта/геолокация API)
    geocoded = "geocoded"  # получены геокодингом по названию
    manual = "manual"      # внесены вручную / из справочника


class StationKind(str, Enum):
    air_post = "air_post"
    industrial_site = "industrial_site"
    radiation_post = "radiation_post"
    water_post = "water_post"
    soil_point = "soil_point"
    other = "other"


class PeriodKind(str, Enum):
    """За какой промежуток времени значение. measured_at = НАЧАЛО промежутка."""

    instant = "instant"
    day = "day"
    month = "month"
    quarter = "quarter"
    year = "year"


class ValueQualifier(str, Enum):
    """Как читать число: равно, меньше, больше, не больше, не меньше."""

    eq = "eq"
    lt = "lt"
    le = "le"
    gt = "gt"
    ge = "ge"


GEO_QUALITY_RANK = {GeoQuality.geocoded: 1, GeoQuality.source: 2, GeoQuality.manual: 3}


def _clean(value: str) -> str:
    """Убирает лишние пробелы и переводы строк (напр. 'Браслав\\n')."""
    return re.sub(r"\s+", " ", value or "").strip()


def to_minsk(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=MINSK)
    return value.astimezone(MINSK)


def to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=MINSK)
    return value.astimezone(UTC)


def parse_datetime(value: str | date | datetime) -> datetime:
    """Разбирает ISO 8601 и «человеческие» даты (01.10.2026, 1 октября 2026 г.)."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = _clean(str(value))
    if not text:
        raise ValueError("пустая дата")
    iso = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(iso)
    except ValueError:
        pass
    # dateutil понимает «1 октября 2026 г.» и «01.10.2026 12:30».
    return date_parser.parse(text, dayfirst=True, fuzzy=True)


class StationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source: str
    external_id: str
    name: str
    kind: StationKind = StationKind.other
    address: str | None = None
    lat: float = Field(ge=LAT_MIN, le=LAT_MAX)
    lon: float = Field(ge=LON_MIN, le=LON_MAX)
    geo_quality: GeoQuality

    @field_validator("name", "external_id", "source")
    @classmethod
    def _norm(cls, value: str) -> str:
        value = _clean(value)
        if not value:
            raise ValueError("не может быть пустым")
        return value

    @field_validator("address")
    @classmethod
    def _norm_addr(cls, value: str | None) -> str | None:
        return _clean(value) or None if value is not None else None


class MeasurementIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    station: StationIn
    parameter: str = Field(pattern=r"^[a-z0-9_]+$")
    parameter_name: str | None = None
    value: Decimal = Field(allow_inf_nan=False)
    unit: str
    measured_at: datetime
    period_kind: PeriodKind = PeriodKind.instant
    pdk: Decimal | None = None
    value_qualifier: ValueQualifier = ValueQualifier.eq
    sub_point: str = ""
    sub_point_name: str | None = None
    source_url: str | None = None
    raw: dict | None = None

    @field_validator("measured_at", mode="before")
    @classmethod
    def _parse_dt(cls, value):
        if isinstance(value, str):
            return parse_datetime(value)
        return value

    @field_validator("measured_at")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return to_utc(value)

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str) -> str:
        value = _clean(value)
        if not value:
            raise ValueError("единица измерения не может быть пустой")
        return value

    @field_validator("parameter_name")
    @classmethod
    def _pname(cls, value: str | None) -> str | None:
        return _clean(value) or None if value is not None else None

    @field_validator("sub_point")
    @classmethod
    def _sub(cls, value: str) -> str:
        return _clean(value)

    @field_validator("sub_point_name")
    @classmethod
    def _sub_name(cls, value: str | None) -> str | None:
        return _clean(value) or None if value is not None else None


_CSV_OPTIONAL = {
    "station_kind",
    "station_address",
    "period_kind",
    "pdk",
    "sub_point",
    "sub_point_name",
    "source_url",
    "parameter_name",
    "value_qualifier",
    "geo_quality",
}


def _decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    text = str(value).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"не число: {value!r}") from exc


class CsvRow(BaseModel):
    """Одна строка CSV (плоский вид MeasurementIn). Порядок полей = порядок колонок."""

    source: str
    station_external_id: str
    station_name: str
    station_kind: StationKind = StationKind.other
    station_address: str | None = None
    lat: float
    lon: float
    parameter: str
    value: Decimal
    unit: str
    measured_at: datetime
    period_kind: PeriodKind = PeriodKind.instant
    pdk: Decimal | None = None
    sub_point: str = ""
    sub_point_name: str | None = None
    source_url: str | None = None
    parameter_name: str | None = None
    value_qualifier: ValueQualifier = ValueQualifier.eq
    # Для загрузок по умолчанию manual: координаты пользователя не должны
    # затираться автосбором. Экспортированный файл сохраняет исходное значение.
    geo_quality: GeoQuality = GeoQuality.manual

    @model_validator(mode="before")
    @classmethod
    def _blank_to_default(cls, data):
        if isinstance(data, dict):
            return {
                key: value
                for key, value in data.items()
                if not (key in _CSV_OPTIONAL and isinstance(value, str) and not value.strip())
            }
        return data

    @field_validator("lat", "lon", mode="before")
    @classmethod
    def _coords(cls, value):
        return _decimal(value)

    @field_validator("value", "pdk", mode="before")
    @classmethod
    def _numbers(cls, value):
        return _decimal(value)

    @field_validator("measured_at", mode="before")
    @classmethod
    def _parse_dt(cls, value):
        if isinstance(value, str):
            return parse_datetime(value)
        return value

    @field_validator("value_qualifier", mode="before")
    @classmethod
    def _qualifier(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return ValueQualifier.eq
        aliases = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge", "=": "eq", "eq": "eq"}
        if isinstance(value, str):
            return aliases.get(value.strip().lower(), value.strip().lower())
        return value

    def to_measurement(self) -> MeasurementIn:
        return MeasurementIn(
            station=StationIn(
                source=self.source,
                external_id=self.station_external_id,
                name=self.station_name,
                kind=self.station_kind,
                address=self.station_address,
                lat=float(self.lat),
                lon=float(self.lon),
                geo_quality=self.geo_quality,
            ),
            parameter=self.parameter,
            parameter_name=self.parameter_name,
            value=self.value,
            unit=normalize_unit(self.unit),
            measured_at=self.measured_at,
            period_kind=self.period_kind,
            pdk=self.pdk,
            value_qualifier=self.value_qualifier,
            sub_point=self.sub_point,
            sub_point_name=self.sub_point_name,
            source_url=self.source_url,
        )


CSV_COLUMNS = list(CsvRow.model_fields.keys())

CSV_REQUIRED = [
    "source",
    "station_external_id",
    "station_name",
    "lat",
    "lon",
    "parameter",
    "value",
    "unit",
    "measured_at",
]

# ---------------------------------------------------------------------------
# Единицы измерения
# ---------------------------------------------------------------------------

UNIT_MAP = {
    "мкЗв/ч": "uSv/h",
    "мкзв/ч": "uSv/h",
    "мкг/м3": "ug/m3",
    "мкг/м³": "ug/m3",
    "мг/м3": "mg/m3",
    "мг/м³": "mg/m3",
    "мг/дм3": "mg/dm3",
    "мг/дм³": "mg/dm3",
    "мг/л": "mg/l",
    "г/м3": "g/m3",
    "ПДК": "pdk_ratio",
    "пдк": "pdk_ratio",
    "доли ПДК": "pdk_ratio",
    "класс": "class",
    "балл": "class",
    "Бк/м3": "Bq/m3",
    "Бк/м³": "Bq/m3",
}


def normalize_unit(raw: str) -> str:
    """Приводит единицу к канонической. Неизвестную возвращает как есть."""
    unit = _clean(raw)
    if not unit:
        return unit
    return UNIT_MAP.get(unit, unit)


_VALUE_RE = re.compile(
    r"^\s*(?P<op><=|>=|<|>)?\s*(?P<num>-?\d+(?:[.,]\d+)?)\s*(?P<unit>.*?)\s*$"
)

_QUALIFIER_MAP = {"<": ValueQualifier.lt, "<=": ValueQualifier.le, ">": ValueQualifier.gt, ">=": ValueQualifier.ge}


def split_value_unit(text: str) -> tuple[Decimal, str, ValueQualifier]:
    """'0.02 ПДК' -> (0.02, 'ПДК', eq); '<0.01 мкг/м3' -> (0.01, 'мкг/м3', lt)."""
    match = _VALUE_RE.fullmatch(_clean(text))
    if not match:
        raise ValueError(f"не удалось разобрать значение с единицей: {text!r}")
    number = Decimal(match.group("num").replace(",", "."))
    unit = match.group("unit")
    qualifier = _QUALIFIER_MAP.get(match.group("op") or "", ValueQualifier.eq)
    return number, unit, qualifier


# ---------------------------------------------------------------------------
# Русские даты/классы/координаты
# ---------------------------------------------------------------------------

_MONTHS_GEN = {
    "января": 1, "февраля": 2, "марта": 3, "матра": 3,  # «матра» — опечатка источника
    "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_MONTHS_NOM = {
    "январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6,
    "июль": 7, "август": 8, "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12,
}
# В источнике встречается «Cентябрь 2026» с латинской C. Заменяем визуальные
# двойники, чтобы не заводить десятки частных случаев.
_LATIN_TO_CYR = str.maketrans(
    {"a": "а", "b": "в", "c": "с", "e": "е", "h": "н", "k": "к", "m": "м",
     "o": "о", "p": "р", "t": "т", "x": "х", "y": "у"}
)


def parse_ru_period(text: str) -> tuple[datetime, PeriodKind]:
    """Разбирает периоды orsha-ecokarta.

    '1 октября 2026 г.'  -> 2026-10-01 00:00 Минск, day
    'Июнь 2026'          -> 2026-06-01 00:00 Минск, month
    '2 квартал 2021 г.'  -> 2021-04-01 00:00 Минск, quarter
    'за 2021 г.'         -> 2021-01-01 00:00 Минск, year
    """
    value = (
        _clean(text or "")
        .lower()
        .translate(_LATIN_TO_CYR)
        .replace("года", "")
        .replace("год", "")
        .replace("г.", "")
        .strip()
    )
    if not value:
        raise ValueError("пустой период")

    match = re.fullmatch(r"(?:за\s+)?(\d)\s*квартал\s*(\d{4})", value)
    if match:
        quarter, year = int(match.group(1)), int(match.group(2))
        if not 1 <= quarter <= 4:
            raise ValueError(f"некорректный квартал: {text!r}")
        month = (quarter - 1) * 3 + 1
        return datetime(year, month, 1, tzinfo=MINSK), PeriodKind.quarter

    match = re.fullmatch(r"(?:за\s+)?(\d{4})", value)
    if match:
        return datetime(int(match.group(1)), 1, 1, tzinfo=MINSK), PeriodKind.year

    match = re.fullmatch(r"(\d{1,2})\s+([а-я]+)\s+(\d{4})", value)
    if match and match.group(2) in _MONTHS_GEN:
        day, month, year = int(match.group(1)), _MONTHS_GEN[match.group(2)], int(match.group(3))
        return datetime(year, month, day, tzinfo=MINSK), PeriodKind.day

    match = re.fullmatch(r"(?:за\s+)?([а-я]+)\s+(\d{4})", value)
    if match and match.group(1) in _MONTHS_NOM:
        return datetime(int(match.group(2)), _MONTHS_NOM[match.group(1)], 1, tzinfo=MINSK), PeriodKind.month

    match = re.fullmatch(r"(\d{4})\s+([а-я]+)", value)
    if match and match.group(2) in _MONTHS_NOM:
        return datetime(int(match.group(1)), _MONTHS_NOM[match.group(2)], 1, tzinfo=MINSK), PeriodKind.month

    raise ValueError(f"не удалось разобрать период: {text!r}")


_CLASS_RE = re.compile(r"(\d+)\s*-\S*\s*класс")
_CLASS_WORDS = {
    "очень хорошее": 1,
    "очень хороший": 1,
    "отличное": 1,
    "отличный": 1,
    "хорошее": 2,
    "хороший": 2,
    "удовлетворительное": 3,
    "удовлетворительный": 3,
    "плохое": 4,
    "плохой": 4,
    "очень плохое": 5,
    "очень плохой": 5,
}


def parse_ru_class(text: str) -> int:
    """'2-ой класс' -> 2; 'хорошее' -> 2."""
    value = _clean(text or "").lower()
    match = _CLASS_RE.fullmatch(value)
    if match:
        return int(match.group(1))
    if value in _CLASS_WORDS:
        return _CLASS_WORDS[value]
    # В RSS вода иногда отдаёт «хорошее» без класса; в карте рядом есть число.
    for word, number in _CLASS_WORDS.items():
        if word in value:
            return number
    raise ValueError(f"не удалось разобрать класс: {text!r}")


_COORDS_RE = re.compile(r"Широта:\s*(-?[\d.]+)\s*Долгота:\s*(-?[\d.]+)")


def parse_ru_coords(text: str) -> tuple[float, float]:
    """'Широта: 54.48 Долгота: 30.39' -> (54.48, 30.39)."""
    match = _COORDS_RE.search(text or "")
    if not match:
        raise ValueError(f"не удалось разобрать координаты: {text!r}")
    return float(match.group(1)), float(match.group(2))


def year_start(year: int) -> datetime:
    return datetime(int(year), 1, 1, tzinfo=MINSK)
