from datetime import datetime
from decimal import Decimal

import pytest

from app.contract import GeoQuality, MeasurementIn, StationIn, StationKind
from app.services.csv_io import iter_export_csv
from app.services.filters import MeasurementFilter
from app.services.ingest import ingest

pytestmark = pytest.mark.integration


def _item(value: str, parameter: str, measured_at: datetime) -> MeasurementIn:
    return MeasurementIn(
        station=StationIn(
            source="test",
            external_id="p1",
            name="Пост 1",
            kind=StationKind.air_post,
            lat=53.9,
            lon=27.56,
            geo_quality=GeoQuality.source,
        ),
        parameter=parameter,
        parameter_name="Тестовый параметр",
        value=Decimal(value),
        unit="mg/m3",
        measured_at=measured_at,
    )


def test_streaming_export_headers_and_geo_quality(db):
    ingest(
        db,
        [
            _item("0.5", "air_co", datetime(2026, 12, 9, 9, 0)),
            _item("0.7", "air_co", datetime(2026, 12, 9, 10, 0)),
        ],
    )
    columns = ["source", "station_name", "parameter", "value", "unit", "geo_quality", "measured_at"]
    payload = b"".join(
        iter_export_csv(
            db,
            MeasurementFilter(),
            columns=columns,
            delimiter=";",
            bom=True,
        )
    )
    assert payload.startswith(b"\xef\xbb\xbf")
    lines = payload.decode("utf-8-sig").splitlines()
    assert lines[0] == ";".join(columns)
    assert len(lines) == 3
    assert lines[1].startswith("test;Пост 1;air_co;0.5;mg/m3;source;")
    assert lines[2].startswith("test;Пост 1;air_co;0.7;mg/m3;source;")
