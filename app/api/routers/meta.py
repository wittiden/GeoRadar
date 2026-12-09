from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routers.catalog import _db_stats, _sources
from app.api.schemas import MetaOut, StatsOut
from app.contract import (
    CSV_COLUMNS,
    CSV_REQUIRED,
    GeoQuality,
    PeriodKind,
    StationKind,
    ValueQualifier,
)
from app.core.config import settings
from app.core.db import get_db
from app.models import CollectionRun, Measurement, Parameter, SourceSnapshot, Station, Upload
from app.services.snapshots import snapshot_stats

router = APIRouter(tags=["meta"])


@router.get("/meta", response_model=MetaOut, summary="Самоописание API: формат CSV, перечисления, источники")
def meta(db: Session = Depends(get_db)):
    return MetaOut(
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timezone="Europe/Minsk",
        csv_columns=CSV_COLUMNS,
        csv_required=CSV_REQUIRED,
        station_kinds=[item.value for item in StationKind],
        period_kinds=[item.value for item in PeriodKind],
        value_qualifiers=[item.value for item in ValueQualifier],
        max_upload_mb=settings.max_upload_mb,
        export_max_rows=settings.export_max_rows,
        sources=_sources(db),
    )


@router.get("/stats", response_model=StatsOut, summary="Сводная статистика по данным")
def stats(db: Session = Depends(get_db)):
    totals = {
        "sources": db.scalar(select(func.count(func.distinct(Station.source)))) or 0,
        "stations": db.scalar(select(func.count(Station.id))) or 0,
        "measurements": db.scalar(select(func.count(Measurement.id))) or 0,
        "parameters": db.scalar(select(func.count(Parameter.code))) or 0,
        "uploads": db.scalar(select(func.count(Upload.id))) or 0,
        "runs": db.scalar(select(func.count(CollectionRun.id))) or 0,
        "snapshots": db.scalar(select(func.count(SourceSnapshot.id))) or 0,
    }
    by_parameter = [
        dict(row._mapping)
        for row in db.execute(
            select(
                Parameter.code,
                Parameter.name,
                Parameter.unit,
                Parameter.category,
                func.count(Measurement.id).label("measurements"),
                func.min(Measurement.measured_at).label("first_measured_at"),
                func.max(Measurement.measured_at).label("last_measured_at"),
            )
            .outerjoin(Measurement, Measurement.parameter == Parameter.code)
            .group_by(Parameter.code)
            .order_by(func.count(Measurement.id).desc())
        )
    ]
    by_period = [
        dict(row._mapping)
        for row in db.execute(
            select(Measurement.period_kind, func.count(Measurement.id).label("measurements"))
            .group_by(Measurement.period_kind)
            .order_by(func.count(Measurement.id).desc())
        )
    ]
    return StatsOut(
        generated_at=datetime.now(UTC),
        totals=totals,
        by_source=list(_db_stats(db).values()),
        by_parameter=by_parameter,
        by_period=by_period,
        snapshots=snapshot_stats(db),
    )


@router.get("/enums", summary="Допустимые значения перечислений")
def enums():
    return {
        "station_kind": [item.value for item in StationKind],
        "period_kind": [item.value for item in PeriodKind],
        "geo_quality": [item.value for item in GeoQuality],
        "value_qualifier": [item.value for item in ValueQualifier],
    }
