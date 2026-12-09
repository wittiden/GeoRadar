from datetime import datetime
from zoneinfo import ZoneInfo

from app.api.deps import inclusive_end
from app.core.metrics import path_label

MINSK = ZoneInfo("Europe/Minsk")


def test_inclusive_end_turns_date_into_end_of_day():
    assert inclusive_end(datetime(2026, 12, 9)) == datetime(2026, 12, 9, 23, 59, 59, 999999, tzinfo=MINSK)


def test_inclusive_end_keeps_explicit_time():
    value = datetime(2026, 12, 9, 12, 30, tzinfo=MINSK)
    assert inclusive_end(value) == value


def test_metrics_labels_normalize_ids_and_source_codes():
    assert path_label("/api/v1/stations/123") == "/api/v1/stations/{id}"
    assert path_label("/api/v1/sources/rad_rss/collect") == "/api/v1/sources/{code}/collect"
    assert path_label("/api/v1/tasks/3f2a1c9e-1111-2222-3333-444455556666") == "/api/v1/tasks/{id}"
