"""Pydantic-схемы API (только вывод/ввод HTTP, не контракт источников)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.contract import to_minsk

T = TypeVar("T")


def _minsk_values(value):
    """Рекурсивно приводит datetime в словарях статистики к Europe/Minsk."""
    if isinstance(value, datetime):
        return to_minsk(value).isoformat(timespec="seconds")
    if isinstance(value, dict):
        return {key: _minsk_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_minsk_values(item) for item in value]
    return value


class Page(BaseModel, Generic[T]):
    total: int
    limit: int
    offset: int
    items: list[T]


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    external_id: str
    name: str
    kind: str
    address: str | None = None
    lat: float
    lon: float
    geo_quality: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    measurements: int | None = None
    last_measured_at: datetime | None = None

    @field_serializer("created_at", "updated_at", "last_measured_at")
    def _dt(self, value: datetime | None) -> str | None:
        return to_minsk(value).isoformat(timespec="seconds") if value else None


class MeasurementOut(BaseModel):
    id: int
    station_id: int
    station_external_id: str
    station_name: str
    station_kind: str
    station_address: str | None = None
    source: str
    lat: float
    lon: float
    parameter: str
    parameter_name: str
    unit: str
    value: Decimal
    pdk: Decimal | None = None
    value_qualifier: str
    period_kind: str
    measured_at: datetime
    sub_point: str
    sub_point_name: str | None = None
    source_url: str | None = None
    upload_id: int | None = None
    fetched_at: datetime

    @field_serializer("measured_at", "fetched_at")
    def _dt(self, value: datetime) -> str:
        return to_minsk(value).isoformat(timespec="seconds")


class MeasurementDetailOut(MeasurementOut):
    raw: dict | None = None


class ParameterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    unit: str
    category: str
    description: str | None = None
    measurements: int | None = None


class SourceOut(BaseModel):
    code: str
    title: str
    description: str
    url: str
    datasets: list[str] = Field(default_factory=list)
    schedule_minutes: int = 0
    registered: bool = True
    stations: int = 0
    measurements: int = 0
    first_measured_at: datetime | None = None
    last_measured_at: datetime | None = None
    last_run_status: str | None = None
    last_run_at: datetime | None = None
    last_error: str | None = None

    @field_serializer("first_measured_at", "last_measured_at", "last_run_at")
    def _dt(self, value: datetime | None) -> str | None:
        return to_minsk(value).isoformat(timespec="seconds") if value else None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    trigger: str
    status: str
    task_id: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: float | None = None
    received: int
    inserted: int
    updated: int
    duplicates: int
    conflicts: int = 0
    rejected: int
    stations: int
    errors: list | None = None

    @field_serializer("started_at", "finished_at")
    def _dt(self, value: datetime | None) -> str | None:
        return to_minsk(value).isoformat(timespec="seconds") if value else None


class UploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str | None = None
    content_type: str | None = None
    size_bytes: int
    sha256: str | None = None
    status: str
    rows_received: int
    rows_inserted: int
    rows_updated: int
    rows_duplicates: int
    rows_rejected: int
    errors: list | None = None
    created_at: datetime
    finished_at: datetime | None = None

    @field_serializer("created_at", "finished_at")
    def _dt(self, value: datetime | None) -> str | None:
        return to_minsk(value).isoformat(timespec="seconds") if value else None


class UploadResultOut(BaseModel):
    upload: UploadOut
    result: dict
    errors: list[dict] = Field(default_factory=list)
    duplicate: bool = False


class ExportRequest(BaseModel):
    source: list[str] | None = None
    station_id: list[int] | None = None
    parameter: list[str] | None = None
    kind: list[str] | None = None
    sub_point: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    q: str | None = None
    bbox: str | None = None
    period_kind: list[str] | None = None
    unit: list[str] | None = None
    upload_id: list[int] | None = None
    ids: list[int] | None = None
    columns: list[str] | None = None
    delimiter: str = ","
    bom: bool = False
    limit: int = 100_000
    offset: int = 0


class CollectResponse(BaseModel):
    mode: str
    source: str
    status: str
    task_id: str | None = None
    run_id: int | None = None
    outcome: dict | None = None
    detail: str | None = None


class TaskOut(BaseModel):
    task_id: str
    state: str
    ready: bool
    successful: bool | None = None
    result: dict | None = None
    error: str | None = None


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    dataset: str
    url: str | None = None
    fetched_at: datetime
    sha256: str
    size_bytes: int
    item_count: int | None = None
    last_seen_at: datetime
    seen_count: int

    @field_serializer("fetched_at", "last_seen_at")
    def _dt(self, value: datetime) -> str:
        return to_minsk(value).isoformat(timespec="seconds")


class StatsOut(BaseModel):
    generated_at: datetime
    totals: dict
    by_source: list[dict]
    by_parameter: list[dict]
    by_period: list[dict]
    snapshots: list[dict]

    @field_serializer("generated_at")
    def _dt(self, value: datetime) -> str:
        return to_minsk(value).isoformat(timespec="seconds")

    @field_serializer("by_source", "by_parameter", "snapshots")
    def _nested_dt(self, value):
        return _minsk_values(value)


class MetaOut(BaseModel):
    app: str
    version: str
    environment: str
    timezone: str
    csv_columns: list[str]
    csv_required: list[str]
    station_kinds: list[str]
    period_kinds: list[str]
    value_qualifiers: list[str]
    max_upload_mb: int
    export_max_rows: int
    sources: list[SourceOut]
