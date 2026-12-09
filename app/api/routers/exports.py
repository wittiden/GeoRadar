"""Алиас выгрузки: /api/v1/export/measurements.csv (то же, что /measurements/export.csv)."""
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_measurement_filter
from app.api.routers.measurements import _export_response
from app.core.config import settings
from app.core.db import get_db
from app.services.filters import MeasurementFilter

router = APIRouter(prefix="/export", tags=["exports"])


@router.get(
    "/measurements.csv",
    summary="Выгрузка измерений в CSV по фильтрам",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_measurements_alias(
    f: MeasurementFilter = Depends(get_measurement_filter),
    columns: list[str] | None = Query(None),
    delimiter: Literal[",", ";", "\t", "|"] = Query(","),
    bom: bool = Query(False),
    limit: int = Query(100_000, ge=1, le=settings.export_max_rows),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return _export_response(db, f, columns=columns, delimiter=delimiter, bom=bom, limit=limit, offset=offset)
