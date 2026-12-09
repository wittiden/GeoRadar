from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_measurement_filter, parse_bbox, validate_range
from app.api.schemas import ExportRequest, MeasurementDetailOut, MeasurementOut, Page
from app.contract import MINSK
from app.core.config import settings
from app.core.db import SessionLocal, get_db
from app.models import Measurement
from app.services.csv_io import content_disposition, iter_export_csv, selected_columns
from app.services.filters import MeasurementFilter, measurement_columns, measurement_select

router = APIRouter(prefix="/measurements", tags=["measurements"])

Delimiter = Literal[",", ";", "\t", "|"]


def _export_response(
    db: Session,
    filters: MeasurementFilter,
    *,
    columns: list[str] | None,
    delimiter: str,
    bom: bool,
    limit: int,
    offset: int,
) -> Response:
    try:
        selected = selected_columns(columns)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    total = db.scalar(filters.apply(measurement_select(func.count(Measurement.id)))) or 0
    returned = max(0, min(limit, total - offset))
    filename = f"georadar_measurements_{datetime.now(MINSK):%Y%m%d_%H%M%S}.csv"
    headers = {
        "Content-Disposition": content_disposition(filename),
        "X-Total-Count": str(total),
        "X-Row-Count": str(returned),
        "X-Truncated": "true" if offset + returned < total else "false",
    }
    def stream():
        # Своя сессия в потоке: StreamingResponse может выполняться в другом
        # потоке threadpool, а SQLAlchemy Session не потокобезопасна.
        with SessionLocal() as stream_db:
            yield from iter_export_csv(
                stream_db,
                filters,
                columns=selected,
                delimiter=delimiter,
                bom=bom,
                limit=limit,
                offset=offset,
            )

    return StreamingResponse(
        stream(),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


@router.get("", response_model=Page[MeasurementOut], summary="Измерения с фильтрами и пагинацией")
def list_measurements(
    f: MeasurementFilter = Depends(get_measurement_filter),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    order: Literal["asc", "desc"] = Query("desc", description="Сортировка по времени измерения"),
    db: Session = Depends(get_db),
):
    sort = Measurement.measured_at.asc() if order == "asc" else Measurement.measured_at.desc()
    rows = db.execute(
        f.apply(measurement_select(*measurement_columns()))
        .order_by(sort, Measurement.id)
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(f.apply(measurement_select(func.count(Measurement.id)))) or 0
    return Page(
        total=total,
        limit=limit,
        offset=offset,
        items=[MeasurementOut(**row._mapping) for row in rows],
    )


@router.get(
    "/export.csv",
    summary="Выгрузка измерений в CSV по тем же фильтрам",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_measurements_csv(
    f: MeasurementFilter = Depends(get_measurement_filter),
    columns: list[str] | None = Query(None, description="Подмножество колонок CSV; по умолчанию все"),
    delimiter: Delimiter = Query(",", description="Разделитель: , ; \\t |"),
    bom: bool = Query(False, description="Добавить UTF-8 BOM для Excel"),
    limit: int = Query(100_000, ge=1, le=settings.export_max_rows),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return _export_response(
        db, f, columns=columns, delimiter=delimiter, bom=bom, limit=limit, offset=offset
    )


@router.post(
    "/export",
    summary="Выгрузка в CSV с выбором измерений (JSON-фильтр)",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_measurements_post(payload: ExportRequest, db: Session = Depends(get_db)):
    if payload.delimiter not in {",", ";", "\t", "|"}:
        raise HTTPException(422, "delimiter: допустимы , ; \\t |")
    if payload.limit < 1 or payload.limit > settings.export_max_rows:
        raise HTTPException(422, f"limit: от 1 до {settings.export_max_rows}")
    date_from_value, date_to_value = validate_range(payload.date_from, payload.date_to)
    filters = MeasurementFilter(
        source=payload.source,
        station_id=payload.station_id,
        parameter=payload.parameter,
        kind=payload.kind,
        sub_point=payload.sub_point,
        date_from=date_from_value,
        date_to=date_to_value,
        q=payload.q,
        bbox=parse_bbox(payload.bbox),
        period_kind=payload.period_kind,
        unit=payload.unit,
        upload_id=payload.upload_id,
        ids=payload.ids,
    )
    return _export_response(
        db,
        filters,
        columns=payload.columns,
        delimiter=payload.delimiter,
        bom=payload.bom,
        limit=payload.limit,
        offset=payload.offset,
    )


@router.get("/{measurement_id}", response_model=MeasurementDetailOut, summary="Одно измерение с raw")
def get_measurement(measurement_id: int, db: Session = Depends(get_db)):
    row = db.execute(
        measurement_select(*measurement_columns(), Measurement.raw).where(Measurement.id == measurement_id)
    ).first()
    if row is None:
        raise HTTPException(404, "measurement not found")
    return MeasurementDetailOut(**row._mapping)
