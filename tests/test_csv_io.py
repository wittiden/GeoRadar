from decimal import Decimal

import pytest

from app.contract import CSV_COLUMNS
from app.services.csv_io import detect_delimiter, parse_csv, rows_to_csv


def test_detect_delimiter():
    assert detect_delimiter("a;b;c\n1;2;3") == ";"
    assert detect_delimiter("a,b,c\n1,2,3") == ","
    assert detect_delimiter("a\tb\tc\n1\t2\t3") == "\t"


def test_parse_csv_semicolon_bom_and_decimal_comma():
    content = (
        "\ufeffsource;station_external_id;station_name;lat;lon;parameter;value;unit;measured_at\n"
        "upload;p1;Пост;53,9;27,56;air_co;0,5;мг/м3;09.12.2026 12:00\n"
        "upload;p2;Пост 2;54,1;30,4;air_no2;0,04;мг/м3;09.12.2026 12:00\n"
    ).encode("utf-8")
    parsed = parse_csv(content)
    assert parsed.delimiter == ";"
    assert parsed.total_rows == 2
    assert len(parsed.rows) == 2
    assert not parsed.errors
    assert parsed.rows[0].value == Decimal("0.5")
    assert parsed.rows[0].lat == 53.9


def test_parse_csv_reports_bad_rows_and_missing_columns():
    with pytest.raises(ValueError, match="обязательных колонок"):
        parse_csv(b"source,station_name\nupload,x\n")

    content = (
        "source,station_external_id,station_name,lat,lon,parameter,value,unit,measured_at\n"
        "upload,p1,Пост,not-a-number,27.56,air_co,0.5,mg/m3,2026-12-09T12:00:00+03:00\n"
    ).encode()
    parsed = parse_csv(content)
    assert parsed.total_rows == 1
    assert not parsed.rows
    assert parsed.errors


def test_rows_to_csv_and_columns():
    rows = [
        {
            "source": "upload",
            "station_external_id": "p1",
            "station_name": "Пост, с запятой",
            "lat": 53.9,
            "lon": 27.56,
            "parameter": "air_co",
            "value": "0.5",
            "unit": "mg/m3",
            "measured_at": "2026-12-09T12:00:00+03:00",
        }
    ]
    data = rows_to_csv(rows, ["source", "station_name", "value"], delimiter=";", bom=True)
    assert data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig")
    assert "source;station_name;value" in text
    assert "Пост, с запятой" in text
    assert CSV_COLUMNS[0] == "source"
