"""Запись станций, параметров и измерений в БД.

Единая точка входа для всех адаптеров и CSV-загрузки. Идемпотентно:
повторная запись тех же данных не создаёт дублей; изменившиеся значения
обновляются. Данные, загруженные пользователем (upload_id != NULL), имеют
приоритет над автосбором: автосбор не перезаписывает исправления.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, literal_column, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.contract import GEO_QUALITY_RANK, GeoQuality, MeasurementIn, StationIn
from app.models import Measurement, Parameter, Station

logger = logging.getLogger(__name__)
BATCH = 1000
MAX_ERRORS = 100


class IngestResult(BaseModel):
    received: int = 0
    inserted: int = 0
    updated: int = 0
    duplicates: int = 0
    conflicts: int = 0
    rejected: int = 0
    stations: int = 0
    parameters: int = 0
    errors: list[str] = Field(default_factory=list)


def guess_category(code: str) -> str:
    if code.startswith("air") or code.startswith("ikav") or code.startswith("rad_air"):
        return "air"
    if code.startswith("water") or code.startswith("rad_water"):
        return "water"
    if code.startswith("emis"):
        return "emission"
    if code.startswith("gamma") or code.startswith("rad"):
        return "radiation"
    return "other"


def _chunks(rows: list, size: int = BATCH):
    for index in range(0, len(rows), size):
        yield rows[index:index + size]


def _unique_stations(stations: Iterable[StationIn]) -> dict[tuple[str, str], StationIn]:
    result: dict[tuple[str, str], StationIn] = {}
    for station in stations:
        result[(station.source, station.external_id)] = station
    return result


def upsert_stations(db: Session, stations: Iterable[StationIn]) -> dict[tuple[str, str], int]:
    """Upsert станций. Координаты с более высоким geo_quality не затираются низким."""
    by_key = _unique_stations(stations)
    if not by_key:
        return {}

    existing = {
        (row.source, row.external_id): row
        for row in db.scalars(
            select(Station).where(
                tuple_(Station.source, Station.external_id).in_(list(by_key.keys()))
            )
        )
    }

    rows: list[dict] = []
    for key, station in by_key.items():
        current = existing.get(key)
        lat, lon, address, geo_quality = station.lat, station.lon, station.address, station.geo_quality
        if current is not None:
            current_rank = GEO_QUALITY_RANK.get(GeoQuality(current.geo_quality), 0)
            new_rank = GEO_QUALITY_RANK.get(station.geo_quality, 0)
            if current_rank > new_rank:
                # Ручная/уточнённая геопривязка важнее автоматической.
                lat, lon = current.lat, current.lon
                address = current.address
                geo_quality = GeoQuality(current.geo_quality)
        rows.append(
            {
                "source": station.source,
                "external_id": station.external_id,
                "name": station.name,
                "kind": station.kind.value,
                "address": address,
                "lat": lat,
                "lon": lon,
                "geo_quality": geo_quality.value,
            }
        )

    station_ids: dict[tuple[str, str], int] = {}
    for chunk in _chunks(rows):
        stmt = insert(Station).values(chunk)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_stations_source_external_id",
            set_={
                "name": stmt.excluded.name,
                "kind": stmt.excluded.kind,
                "address": stmt.excluded.address,
                "lat": stmt.excluded.lat,
                "lon": stmt.excluded.lon,
                "geo_quality": stmt.excluded.geo_quality,
                "updated_at": func.now(),
            },
        ).returning(Station.id, Station.source, Station.external_id)
        for row in db.execute(stmt):
            station_ids[(row.source, row.external_id)] = row.id
    return station_ids


def _ensure_parameters(db: Session, items: list[MeasurementIn]) -> int:
    codes = {item.parameter for item in items}
    if not codes:
        return 0
    existing = set(db.scalars(select(Parameter.code).where(Parameter.code.in_(codes))))
    new: dict[str, dict] = {}
    for item in items:
        if item.parameter in existing or item.parameter in new:
            continue
        new[item.parameter] = {
            "code": item.parameter,
            "name": item.parameter_name or item.parameter,
            "unit": item.unit,
            "category": guess_category(item.parameter),
        }
    if new:
        db.execute(insert(Parameter).values(list(new.values())).on_conflict_do_nothing())
    return len(new)


def ingest(
    db: Session,
    items: list[MeasurementIn],
    *,
    upload_id: int | None = None,
    stations: Iterable[StationIn] | None = None,
) -> IngestResult:
    """Записать пачку измерений и (опционально) справочник станций.

    Коммит делает сам. При ошибке откатывает транзакцию и пробрасывает исключение.
    """
    station_list = list(stations or []) + [item.station for item in items]
    if not items and not station_list:
        return IngestResult()

    try:
        parameters_created = _ensure_parameters(db, items)
        station_ids = upsert_stations(db, station_list)

        rows: list[dict] = []
        for item in items:
            station_id = station_ids.get((item.station.source, item.station.external_id))
            if station_id is None:
                continue
            rows.append(
                {
                    "station_id": station_id,
                    "parameter": item.parameter,
                    "unit": item.unit,
                    "sub_point": item.sub_point,
                    "sub_point_name": item.sub_point_name,
                    "value": item.value,
                    "pdk": item.pdk,
                    "value_qualifier": item.value_qualifier.value,
                    "period_kind": item.period_kind.value,
                    "measured_at": item.measured_at,
                    "source_url": item.source_url,
                    "upload_id": upload_id,
                    "raw": item.raw,
                }
            )

        # В источнике бывают полные дубли (иногда с разными значениями).
        # ON CONFLICT не может обновить одну строку дважды в одном INSERT,
        # поэтому оставляем последнюю версию внутри пачки.
        unique_rows: dict[tuple, dict] = {}
        conflicts = 0
        conflict_errors: list[str] = []
        for row in rows:
            key = (row["station_id"], row["parameter"], row["sub_point"], row["measured_at"])
            previous = unique_rows.get(key)
            if previous is not None and any(
                previous[field] != row[field]
                for field in ("value", "unit", "pdk", "value_qualifier", "period_kind")
            ):
                conflicts += 1
                if len(conflict_errors) < MAX_ERRORS:
                    conflict_errors.append(
                        f"дубль {row['parameter']} @ station={row['station_id']} "
                        f"{row['measured_at'].isoformat()}: {previous['value']} -> {row['value']}"
                    )
            unique_rows[key] = row
        rows = list(unique_rows.values())

        inserted = updated = 0
        for chunk in _chunks(rows):
            stmt = insert(Measurement).values(chunk)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_measurements_series",
                set_={
                    "value": stmt.excluded.value,
                    "unit": stmt.excluded.unit,
                    "pdk": stmt.excluded.pdk,
                    "value_qualifier": stmt.excluded.value_qualifier,
                    "sub_point_name": stmt.excluded.sub_point_name,
                    "period_kind": stmt.excluded.period_kind,
                    "source_url": stmt.excluded.source_url,
                    "upload_id": stmt.excluded.upload_id,
                    "raw": stmt.excluded.raw,
                    "fetched_at": func.now(),
                },
                where=and_(
                    # Автосбор не перезаписывает пользовательские исправления.
                    or_(
                        and_(Measurement.upload_id.is_(None), stmt.excluded.upload_id.is_(None)),
                        stmt.excluded.upload_id.is_not(None),
                    ),
                    # Не трогаем строку, если значение не изменилось (это дубль).
                    or_(
                        Measurement.value.is_distinct_from(stmt.excluded.value),
                        Measurement.unit.is_distinct_from(stmt.excluded.unit),
                        Measurement.pdk.is_distinct_from(stmt.excluded.pdk),
                        Measurement.value_qualifier.is_distinct_from(stmt.excluded.value_qualifier),
                        Measurement.period_kind.is_distinct_from(stmt.excluded.period_kind),
                        Measurement.source_url.is_distinct_from(stmt.excluded.source_url),
                        Measurement.sub_point_name.is_distinct_from(stmt.excluded.sub_point_name),
                    ),
                ),
            ).returning(Measurement.id, literal_column("(xmax = 0)").label("was_inserted"))
            for row in db.execute(stmt):
                if row.was_inserted:
                    inserted += 1
                else:
                    updated += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    duplicates = max(0, len(items) - inserted - updated)
    return IngestResult(
        received=len(items),
        inserted=inserted,
        updated=updated,
        duplicates=duplicates,
        conflicts=conflicts,
        rejected=0,
        stations=len(station_ids),
        parameters=parameters_created,
        errors=conflict_errors,
    )
