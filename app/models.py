from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {str: Text}


class Station(Base):
    __tablename__ = "stations"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_stations_source_external_id"),
        Index("ix_stations_source", "source"),
        Index("ix_stations_lat_lon", "lat", "lon"),
        Index(
            "ix_stations_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str]
    external_id: Mapped[str]
    name: Mapped[str]
    kind: Mapped[str] = mapped_column(server_default="other")
    address: Mapped[str | None]
    lat: Mapped[float] = mapped_column(Double)
    lon: Mapped[float] = mapped_column(Double)
    geo_quality: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Parameter(Base):
    __tablename__ = "parameters"

    code: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    unit: Mapped[str]
    category: Mapped[str] = mapped_column(server_default="other")
    description: Mapped[str | None]


class Upload(Base):
    __tablename__ = "uploads"
    __table_args__ = (Index("ix_uploads_sha256", "sha256"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    filename: Mapped[str | None]
    content_type: Mapped[str | None]
    size_bytes: Mapped[int] = mapped_column(Integer, server_default="0")
    sha256: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="running")
    rows_received: Mapped[int] = mapped_column(Integer, server_default="0")
    rows_inserted: Mapped[int] = mapped_column(Integer, server_default="0")
    rows_updated: Mapped[int] = mapped_column(Integer, server_default="0")
    rows_duplicates: Mapped[int] = mapped_column(Integer, server_default="0")
    rows_rejected: Mapped[int] = mapped_column(Integer, server_default="0")
    errors: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        Index("ix_collection_runs_source_started", "source", "started_at"),
        Index(
            "uq_collection_runs_running_source",
            "source",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str]
    trigger: Mapped[str] = mapped_column(server_default="api")
    status: Mapped[str] = mapped_column(server_default="running")
    task_id: Mapped[str | None]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Double)
    received: Mapped[int] = mapped_column(Integer, server_default="0")
    inserted: Mapped[int] = mapped_column(Integer, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, server_default="0")
    duplicates: Mapped[int] = mapped_column(Integer, server_default="0")
    conflicts: Mapped[int] = mapped_column(Integer, server_default="0")
    rejected: Mapped[int] = mapped_column(Integer, server_default="0")
    stations: Mapped[int] = mapped_column(Integer, server_default="0")
    errors: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))


class SourceSnapshot(Base):
    __tablename__ = "source_snapshots"
    __table_args__ = (
        UniqueConstraint("source", "dataset", "sha256", name="uq_source_snapshots_source_dataset_sha"),
        Index("ix_source_snapshots_source_dataset_fetched", "source", "dataset", "fetched_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str]
    dataset: Mapped[str]
    url: Mapped[str | None]
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sha256: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(Integer, server_default="0")
    item_count: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen_count: Mapped[int] = mapped_column(Integer, server_default="1")


class Measurement(Base):
    __tablename__ = "measurements"
    __table_args__ = (
        UniqueConstraint("station_id", "parameter", "sub_point", "measured_at", name="uq_measurements_series"),
        Index("ix_measurements_parameter_measured_at", "parameter", "measured_at"),
        Index("ix_measurements_measured_at", "measured_at"),
        Index("ix_measurements_station_measured_at", "station_id", "measured_at"),
        Index("ix_measurements_upload_id", "upload_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    station_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("stations.id"))
    parameter: Mapped[str] = mapped_column(ForeignKey("parameters.code"))
    unit: Mapped[str] = mapped_column(server_default="")
    sub_point: Mapped[str] = mapped_column(server_default="")
    sub_point_name: Mapped[str | None]
    value: Mapped[Decimal] = mapped_column(Numeric)
    pdk: Mapped[Decimal | None] = mapped_column(Numeric)
    value_qualifier: Mapped[str] = mapped_column(server_default="eq")
    period_kind: Mapped[str] = mapped_column(server_default="instant")
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source_url: Mapped[str | None]
    upload_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("uploads.id"))
    raw: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
