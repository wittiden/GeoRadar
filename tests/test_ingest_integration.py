from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.contract import GeoQuality, MeasurementIn, PeriodKind, StationIn, StationKind
from app.models import Measurement, Station, Upload
from app.services.ingest import ingest

pytestmark = pytest.mark.integration


def make_item(
    value: str,
    *,
    station_id: str = "p1",
    name: str = "Пост 1",
    sub_point: str = "",
    sub_point_name: str | None = None,
) -> MeasurementIn:
    return MeasurementIn(
        station=StationIn(
            source="upload",
            external_id=station_id,
            name=name,
            kind=StationKind.air_post,
            lat=53.9,
            lon=27.56,
            geo_quality=GeoQuality.source,
        ),
        parameter="air_co",
        parameter_name="Углерод оксид, воздух",
        value=Decimal(value),
        unit="ug/m3",
        measured_at=datetime(2026, 12, 9, 9, 0),
        period_kind=PeriodKind.instant,
        sub_point=sub_point,
        sub_point_name=sub_point_name,
    )


def test_ingest_is_idempotent_and_updates_changed_value(db):
    first = ingest(db, [make_item("10")])
    assert first.inserted == 1
    assert first.stations == 1

    second = ingest(db, [make_item("10")])
    assert second.inserted == 0
    assert second.duplicates == 1

    third = ingest(db, [make_item("12")])
    assert third.updated == 1
    value = db.scalar(select(Measurement.value))
    assert value == Decimal("12")


def test_upload_wins_over_auto_collection(db):
    upload = Upload(filename="x.csv", size_bytes=1, sha256="x", status="success")
    db.add(upload)
    db.commit()

    item = make_item("5")
    ingest(db, [item], upload_id=upload.id)
    auto = ingest(db, [make_item("6")])
    assert auto.duplicates == 1
    assert db.scalar(select(Measurement.value)) == Decimal("5")

    corrected = ingest(db, [make_item("7")], upload_id=upload.id)
    assert corrected.updated == 1
    assert db.scalar(select(Measurement.value)) == Decimal("7")


def test_conflicting_duplicate_is_reported_not_silent(db):
    result = ingest(db, [make_item("10"), make_item("11")])
    assert result.inserted == 1
    assert result.duplicates == 1
    assert result.conflicts == 1
    assert result.errors
    assert db.scalar(select(Measurement.value)) == Decimal("11")


def test_sub_point_name_is_updated(db):
    ingest(db, [make_item("1", sub_point="77", sub_point_name="A")])
    result = ingest(db, [make_item("1", sub_point="77", sub_point_name="B")])
    assert result.updated == 1
    assert db.scalar(select(Measurement.sub_point_name)) == "B"


def test_station_upsert_keeps_manual_coordinates(db):
    manual = make_item("1").station.model_copy(
        update={"geo_quality": GeoQuality.manual, "lat": 53.0, "lon": 27.0}
    )
    ingest(db, [], stations=[manual])
    station = db.scalar(select(Station))
    assert station is not None
    assert station.geo_quality == "manual"
    assert station.lat == 53.0

    ingest(db, [make_item("2")])
    db.refresh(station)
    assert station.geo_quality == "manual"
    assert station.lat == 53.0
