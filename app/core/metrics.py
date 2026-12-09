"""HTTP-метрики без привязки к внутренностям FastAPI-роутера."""
from __future__ import annotations

import re

from prometheus_client import Counter, Gauge, Histogram

_PATH_ID_RE = re.compile(r"/\d+(?=/|$)")
_PATH_UUID_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?=/|$)"
)
_SOURCE_CODE_RE = re.compile(r"(/api/v1/sources/)[^/]+")

REQUEST_COUNT = Counter(
    "georadar_http_requests_total",
    "HTTP-запросы",
    ["method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "georadar_http_request_duration_seconds",
    "Длительность HTTP-запросов",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
REQUEST_IN_PROGRESS = Gauge(
    "georadar_http_requests_in_progress",
    "Запросы в обработке",
    ["method"],
)


def path_label(path: str) -> str:
    """Нормализует id/UUID/код источника, чтобы не плодить метки."""
    path = _SOURCE_CODE_RE.sub(r"\1{code}", path)
    return _PATH_ID_RE.sub("/{id}", _PATH_UUID_RE.sub("/{id}", path))
