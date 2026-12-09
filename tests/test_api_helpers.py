from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from app.api import deps
from app.api.deps import inclusive_end, validate_range
from app.api.schemas import StatsOut
from app.core.metrics import path_label

MINSK = ZoneInfo("Europe/Minsk")


def test_inclusive_end_turns_date_into_end_of_day():
    assert inclusive_end(datetime(2026, 12, 9)) == datetime(2026, 12, 9, 23, 59, 59, 999999, tzinfo=MINSK)


def test_inclusive_end_keeps_explicit_time():
    value = datetime(2026, 12, 9, 12, 30, tzinfo=MINSK)
    assert inclusive_end(value) == value


def test_validate_range_rejects_inverted_dates():
    with pytest.raises(HTTPException) as exc:
        validate_range(datetime(2026, 12, 10), datetime(2026, 12, 9))
    assert exc.value.status_code == 422


def test_validate_range_accepts_normal_dates():
    start, end = validate_range(datetime(2026, 12, 9), datetime(2026, 12, 9))
    assert start == datetime(2026, 12, 9, tzinfo=MINSK)
    assert end == datetime(2026, 12, 9, 23, 59, 59, 999999, tzinfo=MINSK)


def test_require_write_access_uses_configured_key(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_key", "secret-key")
    deps.require_write_access("secret-key")
    with pytest.raises(HTTPException) as exc:
        deps.require_write_access("wrong")
    assert exc.value.status_code == 401
    with pytest.raises(HTTPException):
        deps.require_write_access(None)


def test_require_write_access_supports_unicode_keys(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_key", "секрет-ключа")
    deps.require_write_access("секрет-ключа")
    with pytest.raises(HTTPException):
        deps.require_write_access("секрет-ключ")


def test_require_write_access_open_without_key(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_key", None)
    deps.require_write_access(None)


def test_stats_nested_datetimes_are_minsk():
    value = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    stats = StatsOut(
        generated_at=value,
        totals={},
        by_source=[{"first_measured_at": value, "last_measured_at": None}],
        by_parameter=[{"last_measured_at": value}],
        by_period=[],
        snapshots=[{"last_seen_at": value}],
    )
    dumped = stats.model_dump(mode="json")
    assert dumped["generated_at"] == "2026-12-09T12:00:00+03:00"
    assert dumped["by_source"][0]["first_measured_at"] == "2026-12-09T12:00:00+03:00"
    assert dumped["by_source"][0]["last_measured_at"] is None
    assert dumped["by_parameter"][0]["last_measured_at"] == "2026-12-09T12:00:00+03:00"
    assert dumped["snapshots"][0]["last_seen_at"] == "2026-12-09T12:00:00+03:00"


def test_metrics_labels_normalize_ids_and_source_codes():
    assert path_label("/api/v1/stations/123") == "/api/v1/stations/{id}"
    assert path_label("/api/v1/sources/rad_rss/collect") == "/api/v1/sources/{code}/collect"
    assert path_label("/api/v1/tasks/3f2a1c9e-1111-2222-3333-444455556666") == "/api/v1/tasks/{id}"
