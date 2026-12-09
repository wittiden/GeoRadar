import secrets
from datetime import datetime, timedelta

from fastapi import Header, HTTPException, Query

from app.core.config import settings
from app.services.filters import MeasurementFilter, StationFilter, aware

BBOX_DESC = "Рамка: minLon,minLat,maxLon,maxLat (например 23,51,33,56.5)"


def parse_bbox(raw: str | None) -> tuple[float, float, float, float] | None:
    if raw is None:
        return None
    try:
        min_lon, min_lat, max_lon, max_lat = (float(part) for part in raw.split(","))
    except ValueError:
        raise HTTPException(422, "bbox: нужно 4 числа через запятую: minLon,minLat,maxLon,maxLat") from None
    if min_lon >= max_lon or min_lat >= max_lat:
        raise HTTPException(422, "bbox: min должен быть меньше max")
    return min_lon, min_lat, max_lon, max_lat


def inclusive_end(value: datetime | None) -> datetime | None:
    """date_to без времени (00:00) трактуем как конец суток, а не начало."""
    value = aware(value)
    if value is not None and (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
        return value + timedelta(days=1) - timedelta(microseconds=1)
    return value


def validate_range(
    date_from: datetime | None, date_to: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Нормализует границы и отклоняет перевёрнутый диапазон."""
    from_value = aware(date_from)
    to_value = inclusive_end(date_to)
    if from_value is not None and to_value is not None and from_value > to_value:
        raise HTTPException(422, "date_from должен быть меньше или равен date_to")
    return from_value, to_value


def get_station_filter(
    source: list[str] | None = Query(None, description="Источник; можно несколько: ?source=a&source=b"),
    kind: list[str] | None = Query(None, description="Тип станции"),
    bbox: str | None = Query(None, description=BBOX_DESC),
    q: str | None = Query(None, description="Подстрока в названии"),
    parameter: list[str] | None = Query(None, description="Только станции, где есть этот параметр"),
) -> StationFilter:
    return StationFilter(source=source, kind=kind, bbox=parse_bbox(bbox), q=q, parameter=parameter)


def get_measurement_filter(
    source: list[str] | None = Query(None, description="Источник; можно несколько"),
    station_id: list[int] | None = Query(None, description="id станции; можно несколько"),
    parameter: list[str] | None = Query(None, description="Код параметра; можно несколько"),
    kind: list[str] | None = Query(None, description="Тип станции"),
    sub_point: str | None = Query(None, description="Точный sub_point (напр. номер источника выбросов)"),
    date_from: datetime | None = Query(None, description="С (включительно). Без пояса = Europe/Minsk"),
    date_to: datetime | None = Query(None, description="По (включительно). Без пояса = Europe/Minsk"),
    q: str | None = Query(None, description="Подстрока в названии станции"),
    bbox: str | None = Query(None, description=BBOX_DESC),
    period_kind: list[str] | None = Query(None, description="instant/day/month/quarter/year"),
    unit: list[str] | None = Query(None, description="Единица измерения"),
    upload_id: list[int] | None = Query(None, description="Загруженные файлы; можно несколько"),
    ids: list[int] | None = Query(None, description="Явный выбор измерений по id (для выгрузки)"),
) -> MeasurementFilter:
    date_from_value, date_to_value = validate_range(date_from, date_to)
    return MeasurementFilter(
        source=source,
        station_id=station_id,
        parameter=parameter,
        kind=kind,
        sub_point=sub_point,
        date_from=date_from_value,
        date_to=date_to_value,
        q=q,
        bbox=parse_bbox(bbox),
        period_kind=period_kind,
        unit=unit,
        upload_id=upload_id,
        ids=ids,
    )


def require_write_access(x_api_key: str | None = Header(None, alias="X-API-Key")) -> None:
    """Если API_KEY задан, POST-ручки требуют заголовок X-API-Key."""
    if not settings.api_key:
        return
    # compare_digest для str поддерживает только ASCII; ключ может быть Unicode.
    supplied = (x_api_key or "").encode("utf-8")
    expected = settings.api_key.encode("utf-8")
    if not x_api_key or not secrets.compare_digest(supplied, expected):
        raise HTTPException(401, "неверный или отсутствующий X-API-Key")
