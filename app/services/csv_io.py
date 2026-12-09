"""CSV: импорт, экспорт, шаблон и отчёт об ошибках.

Один формат в обе стороны: выгруженный файл можно загрузить обратно.
Разделитель при импорте определяется автоматически (`, ; \\t |`), кодировка
UTF-8/UTF-8-BOM. Десятичная запятая в значениях тоже принимается.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import pandas as pd
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.contract import (
    CSV_COLUMNS,
    CSV_REQUIRED,
    MINSK,
    CsvRow,
    MeasurementIn,
    to_minsk,
)
from app.models import Measurement, Upload
from app.services.filters import MeasurementFilter, measurement_columns, measurement_select
from app.services.ingest import IngestResult, ingest

logger = logging.getLogger(__name__)

MAX_ERRORS = 100


@dataclass
class CsvParseResult:
    rows: list[CsvRow] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    total_rows: int = 0
    columns: list[str] = field(default_factory=list)
    delimiter: str = ","


def detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        counts = {sep: sample.count(sep) for sep in (",", ";", "\t", "|")}
        return max(counts, key=counts.get) if max(counts.values()) > 0 else ","


def parse_csv(content: bytes, *, max_errors: int = MAX_ERRORS) -> CsvParseResult:
    if not content or not content.strip():
        raise ValueError("файл пуст")
    sample = content[:8192].decode("utf-8-sig", "replace")
    delimiter = detect_delimiter(sample)
    try:
        frame = pd.read_csv(
            io.BytesIO(content),
            dtype=str,
            keep_default_na=False,
            sep=delimiter,
            encoding="utf-8-sig",
            engine="python",
        )
    except Exception as exc:
        raise ValueError(f"не удалось прочитать CSV: {exc}") from exc
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    missing = [column for column in CSV_REQUIRED if column not in frame.columns]
    if missing:
        raise ValueError(f"в CSV нет обязательных колонок: {', '.join(missing)}")
    frame = frame.fillna("")
    total = len(frame)
    rows: list[CsvRow] = []
    errors: list[dict] = []
    for index, raw in enumerate(frame.to_dict(orient="records"), start=2):  # 2 = первая строка данных
        if not any(str(value).strip() for value in raw.values()):
            continue
        data = {key: ("" if value is None else str(value).strip()) for key, value in raw.items()}
        if not data.get("source"):
            data["source"] = "upload"
        try:
            rows.append(CsvRow.model_validate(data))
        except ValidationError as exc:
            if len(errors) < max_errors:
                for error in exc.errors():
                    errors.append(
                        {
                            "row": index,
                            "field": ".".join(str(part) for part in error["loc"]),
                            "error": error["msg"],
                        }
                    )
    return CsvParseResult(
        rows=rows,
        errors=errors,
        total_rows=total,
        columns=list(frame.columns),
        delimiter=delimiter,
    )


def csv_template() -> bytes:
    example = {
        "source": "upload",
        "station_external_id": "post-1",
        "station_name": "Пример поста",
        "station_kind": "air_post",
        "station_address": "г. Минск, ул. Примерная, 1",
        "lat": "53.900000",
        "lon": "27.566667",
        "parameter": "air_co",
        "value": "0.5",
        "unit": "mg/m3",
        "measured_at": "2026-12-09T12:00:00+03:00",
        "period_kind": "instant",
        "pdk": "5",
        "sub_point": "",
        "sub_point_name": "",
        "source_url": "https://example.org/source",
        "parameter_name": "Углерод оксид, воздух",
        "value_qualifier": "eq",
        "geo_quality": "manual",
    }
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerow(example)
    return buffer.getvalue().encode("utf-8-sig")


def _serialize_row(row) -> dict:
    data = dict(row._mapping)
    value = data.get("value")
    if isinstance(value, Decimal):
        data["value"] = str(value)
    pdk = data.get("pdk")
    if isinstance(pdk, Decimal):
        data["pdk"] = str(pdk)
    for key in ("measured_at", "fetched_at"):
        if isinstance(data.get(key), datetime):
            data[key] = to_minsk(data[key]).isoformat(timespec="seconds")
    return data


def selected_columns(columns: list[str] | None) -> list[str]:
    selected = columns or CSV_COLUMNS
    unknown = [column for column in selected if column not in CSV_COLUMNS]
    if unknown:
        raise ValueError(f"неизвестные колонки: {', '.join(unknown)}")
    if not selected:
        raise ValueError("не выбран ни одна колонка")
    return selected


def export_rows(
    db: Session,
    filters: MeasurementFilter,
    *,
    columns: list[str] | None = None,
    limit: int = 100_000,
    offset: int = 0,
) -> tuple[list[dict], int]:
    selected_columns(columns)

    base = filters.apply(measurement_select(*measurement_columns()))
    total = db.scalar(filters.apply(measurement_select(func.count(Measurement.id)))) or 0
    rows = db.execute(
        base.order_by(Measurement.measured_at.asc(), Measurement.id.asc()).limit(limit).offset(offset)
    ).all()
    return [_serialize_row(row) for row in rows], total


def iter_export_csv(
    db: Session,
    filters: MeasurementFilter,
    *,
    columns: list[str] | None = None,
    delimiter: str = ",",
    bom: bool = False,
    limit: int = 100_000,
    offset: int = 0,
    batch_size: int = 5000,
):
    """Потоковая выгрузка CSV: не держит все строки и pandas в памяти."""
    selected = selected_columns(columns)
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=selected,
        delimiter=delimiter,
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
        extrasaction="ignore",
        restval="",
    )
    writer.writeheader()
    if bom:
        yield "\ufeff".encode("utf-8")
    yield buffer.getvalue().encode("utf-8")
    buffer.seek(0)
    buffer.truncate(0)

    stmt = (
        filters.apply(measurement_select(*measurement_columns()))
        .order_by(Measurement.measured_at.asc(), Measurement.id.asc())
        .limit(limit)
        .offset(offset)
        .execution_options(stream_results=True, yield_per=batch_size)
    )
    for row in db.execute(stmt):
        writer.writerow(_serialize_row(row))
        if buffer.tell() >= 64 * 1024:
            yield buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate(0)
    if buffer.tell():
        yield buffer.getvalue().encode("utf-8")


def rows_to_csv(rows: list[dict], columns: list[str], *, delimiter: str = ",", bom: bool = False) -> bytes:
    frame = pd.DataFrame(rows, columns=columns)
    text = frame.to_csv(
        index=False,
        sep=delimiter,
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
        na_rep="",
    )
    data = text.encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if bom else data


def content_disposition(filename: str) -> str:
    safe = filename.replace('"', "").replace("\n", "").replace("\r", "")
    return f'attachment; filename="{safe}"; filename*=UTF-8\'\'{safe}'


class UploadError(ValueError):
    pass


def create_upload(
    db: Session, *, filename: str | None, content_type: str | None, content: bytes
) -> Upload:
    upload = Upload(
        filename=filename,
        content_type=content_type,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        status="running",
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)
    return upload


def import_csv(db: Session, upload: Upload, content: bytes) -> tuple[Upload, IngestResult, list[dict]]:
    try:
        parsed = parse_csv(content)
    except ValueError as exc:
        upload.status = "failed"
        upload.errors = [{"row": None, "field": None, "error": str(exc)}]
        upload.finished_at = datetime.now(MINSK)
        db.commit()
        raise UploadError(str(exc)) from exc

    items: list[MeasurementIn] = []
    errors = list(parsed.errors)
    for row in parsed.rows:
        try:
            items.append(row.to_measurement())
        except (ValidationError, ValueError) as exc:
            if len(errors) < MAX_ERRORS:
                errors.append({"row": None, "field": None, "error": str(exc)})

    result = IngestResult()
    try:
        if items:
            result = ingest(db, items, upload_id=upload.id)
            for message in result.errors:
                if len(errors) >= MAX_ERRORS:
                    break
                errors.append({"row": None, "field": "conflict", "error": message})
        upload.rows_received = parsed.total_rows
        upload.rows_inserted = result.inserted
        upload.rows_updated = result.updated
        upload.rows_duplicates = result.duplicates
        upload.rows_rejected = max(0, parsed.total_rows - len(items))
        upload.errors = errors or None
        upload.status = "success" if not errors else "partial"
        upload.finished_at = datetime.now(MINSK)
        db.commit()
    except Exception as exc:
        db.rollback()
        upload = db.get(Upload, upload.id) or upload
        upload.status = "failed"
        upload.errors = [{"row": None, "field": None, "error": f"{type(exc).__name__}: {exc}"}]
        upload.finished_at = datetime.now(MINSK)
        db.commit()
        raise
    logger.info(
        "csv imported",
        extra={
            "upload_id": upload.id,
            "rows": parsed.total_rows,
            "inserted": result.inserted,
            "updated": result.updated,
            "duplicates": result.duplicates,
            "errors": len(errors),
        },
    )
    return upload, result, errors


def upload_errors_csv(errors: list[dict] | None) -> bytes:
    buffer = io.StringIO()
    fieldnames = ["row", "field", "error"]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for error in errors or []:
        writer.writerow({key: error.get(key, "") for key in fieldnames})
    return buffer.getvalue().encode("utf-8-sig")
