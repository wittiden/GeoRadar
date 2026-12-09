from datetime import datetime
from decimal import Decimal

import pytest

from app.contract import (
    MINSK,
    CsvRow,
    PeriodKind,
    ValueQualifier,
    normalize_unit,
    parse_ru_class,
    parse_ru_coords,
    parse_ru_period,
    split_value_unit,
)


@pytest.mark.parametrize(
    ("text", "expected", "kind"),
    [
        ("1 октября 2026 г.", datetime(2026, 10, 1, tzinfo=MINSK), PeriodKind.day),
        ("7 декабря 2026 г.", datetime(2026, 12, 7, tzinfo=MINSK), PeriodKind.day),
        ("Июнь 2026", datetime(2026, 6, 1, tzinfo=MINSK), PeriodKind.month),
        ("за март 2021 г.", datetime(2021, 3, 1, tzinfo=MINSK), PeriodKind.month),
        ("Cентябрь 2026", datetime(2026, 9, 1, tzinfo=MINSK), PeriodKind.month),
        ("2 квартал 2021 г.", datetime(2021, 4, 1, tzinfo=MINSK), PeriodKind.quarter),
        ("1 квартал 2020 года", datetime(2020, 1, 1, tzinfo=MINSK), PeriodKind.quarter),
        ("за 2021 г.", datetime(2021, 1, 1, tzinfo=MINSK), PeriodKind.year),
    ],
)
def test_parse_ru_period(text, expected, kind):
    assert parse_ru_period(text) == (expected, kind)


def test_parse_ru_period_typo_from_source():
    assert parse_ru_period("12 матра 2026 г.") == (
        datetime(2026, 3, 12, tzinfo=MINSK),
        PeriodKind.day,
    )


def test_parse_ru_period_rejects_garbage():
    with pytest.raises(ValueError):
        parse_ru_period("позавчера")


@pytest.mark.parametrize(
    ("raw", "value", "unit", "qualifier"),
    [
        ("0.02 ПДК", Decimal("0.02"), "ПДК", ValueQualifier.eq),
        ("<0.01 мкг/м3", Decimal("0.01"), "мкг/м3", ValueQualifier.lt),
        ("1340", Decimal("1340"), "", ValueQualifier.eq),
        ("0,5 мг/м3", Decimal("0.5"), "мг/м3", ValueQualifier.eq),
    ],
)
def test_split_value_unit(raw, value, unit, qualifier):
    assert split_value_unit(raw) == (value, unit, qualifier)


def test_normalize_unit():
    assert normalize_unit("мкЗв/ч") == "uSv/h"
    assert normalize_unit("мкг/м³") == "ug/m3"
    assert normalize_unit("неизвестно") == "неизвестно"


def test_parse_ru_coords_and_class():
    assert parse_ru_coords("Широта: 54.489 Долгота: 30.396") == (54.489, 30.396)
    assert parse_ru_class("2-ой класс") == 2
    assert parse_ru_class("хорошее") == 2
    assert parse_ru_class("удовлетворительное") == 3


def test_csv_row_roundtrip_and_decimal_comma():
    row = CsvRow.model_validate(
        {
            "source": "upload",
            "station_external_id": "p1",
            "station_name": "Пост",
            "station_kind": "air_post",
            "lat": "53,9",
            "lon": "27,56",
            "parameter": "air_co",
            "value": "0,5",
            "unit": "мг/м3",
            "measured_at": "09.12.2026 12:00",
            "pdk": "5",
            "value_qualifier": "<",
        }
    )
    assert row.lat == 53.9
    assert row.value == Decimal("0.5")
    assert row.value_qualifier == ValueQualifier.lt
    measurement = row.to_measurement()
    assert measurement.station.name == "Пост"
    assert measurement.station.geo_quality.value == "manual"
    assert measurement.measured_at.tzinfo is not None
    assert measurement.value == Decimal("0.5")
