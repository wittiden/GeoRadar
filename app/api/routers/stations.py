from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_station_filter
from app.api.schemas import Page, StationOut
from app.contract import to_minsk
from app.core.db import get_db
from app.models import Measurement, Station
from app.services.filters import StationFilter

router = APIRouter(prefix="/stations", tags=["stations"])


def _counts_subquery():
    return (
        select(
            Measurement.station_id.label("station_id"),
            func.count(Measurement.id).label("measurements"),
            func.max(Measurement.measured_at).label("last_measured_at"),
        )
        .group_by(Measurement.station_id)
        .subquery()
    )


def _station_out(station: Station, measurements: int | None, last_measured_at) -> StationOut:
    return StationOut(
        id=station.id,
        source=station.source,
        external_id=station.external_id,
        name=station.name,
        kind=station.kind,
        address=station.address,
        lat=station.lat,
        lon=station.lon,
        geo_quality=station.geo_quality,
        created_at=station.created_at,
        updated_at=station.updated_at,
        measurements=measurements,
        last_measured_at=last_measured_at,
    )


@router.get("", response_model=Page[StationOut], summary="Список станций")
def list_stations(
    f: StationFilter = Depends(get_station_filter),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    counts = _counts_subquery()
    stmt = (
        f.apply(
            select(Station, counts.c.measurements, counts.c.last_measured_at)
            .outerjoin(counts, counts.c.station_id == Station.id)
        )
        .order_by(Station.source, Station.name, Station.id)
        .limit(limit)
        .offset(offset)
    )
    rows = db.execute(stmt).all()
    total = db.scalar(f.apply(select(func.count(Station.id)))) or 0
    return Page(
        total=total,
        limit=limit,
        offset=offset,
        items=[_station_out(station, measurements, last) for station, measurements, last in rows],
    )


# Объявлен ДО /{station_id}, чтобы "geojson" не разбирался как id.
@router.get("/geojson", summary="Станции как GeoJSON FeatureCollection (для карты)")
def stations_geojson(
    f: StationFilter = Depends(get_station_filter),
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
):
    counts = _counts_subquery()
    rows = db.execute(
        f.apply(
            select(Station, counts.c.measurements, counts.c.last_measured_at)
            .outerjoin(counts, counts.c.station_id == Station.id)
        )
        .order_by(Station.id)
        .limit(limit)
    ).all()
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [station.lon, station.lat]},
                "properties": {
                    "id": station.id,
                    "source": station.source,
                    "external_id": station.external_id,
                    "name": station.name,
                    "kind": station.kind,
                    "address": station.address,
                    "geo_quality": station.geo_quality,
                    "measurements": measurements or 0,
                    "last_measured_at": to_minsk(last).isoformat(timespec="seconds") if last else None,
                },
            }
            for station, measurements, last in rows
        ],
    }


@router.get("/{station_id}", response_model=StationOut, summary="Одна станция")
def get_station(station_id: int, db: Session = Depends(get_db)):
    counts = _counts_subquery()
    row = db.execute(
        select(Station, counts.c.measurements, counts.c.last_measured_at)
        .outerjoin(counts, counts.c.station_id == Station.id)
        .where(Station.id == station_id)
    ).first()
    if row is None:
        raise HTTPException(404, "station not found")
    station, measurements, last = row
    return _station_out(station, measurements, last)
