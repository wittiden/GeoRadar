"""Оркестрация сбора: аудит-запуск, снимки, ingest, метрики."""
from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

from prometheus_client import Counter, Gauge
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CollectionRun
from app.services.ingest import IngestResult, ingest
from app.services.snapshots import make_sink
from app.sources.base import SourceData
from app.sources.registry import AUTO_COLLECT, REGISTRY

logger = logging.getLogger(__name__)

COLLECTIONS = Counter("georadar_collections_total", "Запуски сбора", ["source", "status"])
INGESTED = Counter("georadar_measurements_total", "Записи измерений", ["source", "result"])
LAST_SUCCESS = Gauge("georadar_source_last_success_timestamp", "Время последнего успешного сбора", ["source"])


class CollectionInProgress(RuntimeError):
    def __init__(self, source: str, run_id: int) -> None:
        self.source = source
        self.run_id = run_id
        super().__init__(f"Сбор {source} уже выполняется (run_id={run_id})")


class CollectionOutcome(BaseModel):
    run_id: int
    source: str
    status: str
    duration_ms: float
    result: IngestResult
    errors: list[str] = Field(default_factory=list)


def _running_run(db: Session, source: str, stale_after_minutes: int = 60) -> CollectionRun | None:
    cutoff = datetime.now(UTC) - timedelta(minutes=stale_after_minutes)
    return db.scalar(
        select(CollectionRun)
        .where(
            CollectionRun.source == source,
            CollectionRun.status == "running",
            CollectionRun.started_at >= cutoff,
        )
        .order_by(CollectionRun.started_at.desc())
        .limit(1)
    )


def _abort_running(db: Session, source: str, reason: str) -> None:
    result = db.execute(
        update(CollectionRun)
        .where(CollectionRun.source == source, CollectionRun.status == "running")
        .values(status="failed", finished_at=datetime.now(UTC), errors=[reason])
    )
    if result.rowcount:
        db.commit()
        logger.warning("running runs aborted", extra={"source": source, "count": result.rowcount})


def _fail_stale_runs(db: Session, source: str, stale_after_minutes: int = 60) -> None:
    """Закрывает «зависшие» running-запуски, чтобы partial unique index не блокировал новый."""
    cutoff = datetime.now(UTC) - timedelta(minutes=stale_after_minutes)
    result = db.execute(
        update(CollectionRun)
        .where(
            CollectionRun.source == source,
            CollectionRun.status == "running",
            CollectionRun.started_at < cutoff,
        )
        .values(
            status="failed",
            finished_at=datetime.now(UTC),
            errors=["stale running run: закрыт автоматически"],
        )
    )
    if result.rowcount:
        db.commit()
        logger.warning("stale runs closed", extra={"source": source, "count": result.rowcount})


def run_collection(
    db: Session,
    source: str,
    *,
    trigger: str = "api",
    task_id: str | None = None,
    force: bool = False,
) -> CollectionOutcome:
    if source not in REGISTRY:
        raise KeyError(source)

    if force:
        _abort_running(db, source, "aborted by force=true")
    else:
        running = _running_run(db, source)
        if running is not None:
            raise CollectionInProgress(source, running.id)
    _fail_stale_runs(db, source)

    run = CollectionRun(source=source, trigger=trigger, status="running", task_id=task_id)
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        running = _running_run(db, source)
        if running is not None:
            raise CollectionInProgress(source, running.id) from None
        raise
    db.refresh(run)

    started = time.perf_counter()
    adapter = None
    errors: list[str] = []
    try:
        adapter_cls = REGISTRY[source]
        adapter = adapter_cls(snapshot_sink=make_sink(db))
        data = adapter.fetch()
        if not isinstance(data, SourceData):
            raise TypeError(f"{source}: fetch() должен вернуть SourceData, получено {type(data)!r}")
        errors = list(data.errors)
        result = ingest(db, data.measurements, stations=data.stations)
        result.errors.extend(errors[:100])
        result.rejected += len(errors)
        status = "success" if not errors and result.rejected == 0 else "partial"
    except Exception as exc:
        db.rollback()
        duration = (time.perf_counter() - started) * 1000
        run = db.get(CollectionRun, run.id)
        if run is not None:
            run.status = "failed"
            run.finished_at = datetime.now(UTC)
            run.duration_ms = round(duration, 1)
            run.errors = [f"{type(exc).__name__}: {exc}"]
            db.commit()
        COLLECTIONS.labels(source=source, status="failed").inc()
        logger.exception("collection failed", extra={"source": source, "run_id": run.id if run else None})
        raise
    finally:
        if adapter is not None:
            adapter.close()

    duration = (time.perf_counter() - started) * 1000
    run = db.get(CollectionRun, run.id)
    assert run is not None
    run.status = status
    run.finished_at = datetime.now(UTC)
    run.duration_ms = round(duration, 1)
    run.received = result.received
    run.inserted = result.inserted
    run.updated = result.updated
    run.duplicates = result.duplicates
    run.conflicts = result.conflicts
    run.rejected = result.rejected
    run.stations = result.stations
    run.errors = result.errors or None
    db.commit()

    COLLECTIONS.labels(source=source, status=status).inc()
    INGESTED.labels(source=source, result="inserted").inc(result.inserted)
    INGESTED.labels(source=source, result="updated").inc(result.updated)
    if status == "success":
        LAST_SUCCESS.labels(source=source).set_to_current_time()
    logger.info(
        "collection finished",
        extra={
            "source": source,
            "run_id": run.id,
            "status": status,
            "duration_ms": run.duration_ms,
            **result.model_dump(exclude={"errors"}),
            "errors": len(result.errors),
        },
    )
    return CollectionOutcome(
        run_id=run.id,
        source=source,
        status=status,
        duration_ms=run.duration_ms or 0,
        result=result,
        errors=result.errors,
    )


def collect_all(
    db: Session,
    *,
    trigger: str = "api",
    sources: list[str] | None = None,
    force: bool = False,
) -> tuple[list[CollectionOutcome], list[dict]]:
    outcomes: list[CollectionOutcome] = []
    failures: list[dict] = []
    for source in sources or AUTO_COLLECT:
        try:
            outcomes.append(run_collection(db, source, trigger=trigger, force=force))
        except Exception as exc:
            logger.exception("collect all: source failed", extra={"source": source})
            failures.append({"source": source, "error": f"{type(exc).__name__}: {exc}"})
    return outcomes, failures
