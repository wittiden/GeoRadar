import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_write_access
from app.api.schemas import CollectResponse, ParameterOut, SourceOut, TaskOut
from app.contract import SOURCE_UPLOAD
from app.core.db import get_db
from app.models import CollectionRun, Measurement, Parameter, Station
from app.services.collections import CollectionInProgress, collect_all, run_collection
from app.sources.registry import AUTO_COLLECT, REGISTRY

logger = logging.getLogger(__name__)
router = APIRouter(tags=["catalog"])

UPLOAD_META = {
    "title": "Загрузка CSV",
    "description": "Данные, загруженные пользователем через POST /api/v1/uploads/csv.",
    "url": "/api/v1/uploads/csv",
    "datasets": ["csv"],
    "schedule_minutes": 0,
}


def _db_stats(db: Session) -> dict[str, dict]:
    stmt = (
        select(
            Station.source,
            func.count(func.distinct(Station.id)).label("stations"),
            func.count(Measurement.id).label("measurements"),
            func.min(Measurement.measured_at).label("first_measured_at"),
            func.max(Measurement.measured_at).label("last_measured_at"),
        )
        .select_from(Station)
        .outerjoin(Measurement, Measurement.station_id == Station.id)
        .group_by(Station.source)
    )
    return {row.source: dict(row._mapping) for row in db.execute(stmt)}


def _last_runs(db: Session) -> dict[str, CollectionRun]:
    rows = db.scalars(select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(200)).all()
    result: dict[str, CollectionRun] = {}
    for run in rows:
        result.setdefault(run.source, run)
    return result


def _sources(db: Session) -> list[SourceOut]:
    stats = _db_stats(db)
    last_runs = _last_runs(db)
    result: list[SourceOut] = []
    for code, adapter in REGISTRY.items():
        row = stats.get(code, {})
        last = last_runs.get(code)
        result.append(
            SourceOut(
                code=code,
                title=adapter.title,
                description=adapter.description,
                url=adapter.url,
                datasets=list(adapter.datasets),
                schedule_minutes=adapter.schedule_minutes,
                registered=True,
                stations=row.get("stations") or 0,
                measurements=row.get("measurements") or 0,
                first_measured_at=row.get("first_measured_at"),
                last_measured_at=row.get("last_measured_at"),
                last_run_status=last.status if last else None,
                last_run_at=last.started_at if last else None,
                last_error=(last.errors or [None])[0] if last and last.errors else None,
            )
        )
    if SOURCE_UPLOAD not in stats:
        # Источник «upload» существует всегда, даже пока не было ни одной загрузки.
        stats[SOURCE_UPLOAD] = {
            "stations": 0,
            "measurements": 0,
            "first_measured_at": None,
            "last_measured_at": None,
        }

    for code, row in stats.items():
        if code in REGISTRY:
            continue
        meta = UPLOAD_META if code == SOURCE_UPLOAD else {
            "title": code,
            "description": "Источник есть в БД, но адаптер не зарегистрирован.",
            "url": "",
            "datasets": [],
            "schedule_minutes": 0,
        }
        last = last_runs.get(code)
        result.append(
            SourceOut(
                code=code,
                title=meta["title"],
                description=meta["description"],
                url=meta["url"],
                datasets=meta["datasets"],
                schedule_minutes=meta["schedule_minutes"],
                registered=False,
                stations=row.get("stations") or 0,
                measurements=row.get("measurements") or 0,
                first_measured_at=row.get("first_measured_at"),
                last_measured_at=row.get("last_measured_at"),
                last_run_status=last.status if last else None,
                last_run_at=last.started_at if last else None,
                last_error=(last.errors or [None])[0] if last and last.errors else None,
            )
        )
    return sorted(result, key=lambda item: item.code)


@router.get("/sources", response_model=list[SourceOut], summary="Источники, расписание и объём данных")
def list_sources(db: Session = Depends(get_db)):
    return _sources(db)


@router.get("/sources/{code}", response_model=SourceOut, summary="Один источник")
def get_source(code: str, db: Session = Depends(get_db)):
    for source in _sources(db):
        if source.code == code:
            return source
    raise HTTPException(404, f"unknown source {code!r}")


@router.post(
    "/sources/{code}/collect",
    response_model=CollectResponse,
    dependencies=[Depends(require_write_access)],
    summary="Запустить сбор источника (sync=true или Celery-задача)",
)
def collect_source(
    code: str,
    sync: bool = Query(False, description="true — ждать завершения; false — поставить задачу в Celery"),
    force: bool = Query(False, description="Закрыть текущий/зависший запуск как failed и начать новый"),
    db: Session = Depends(get_db),
):
    if code not in REGISTRY:
        raise HTTPException(404, f"unknown source {code!r}; registered: {sorted(REGISTRY)}")
    if sync:
        try:
            outcome = run_collection(db, code, trigger="api", force=force)
        except CollectionInProgress as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            logger.exception("collect failed", extra={"source": code})
            raise HTTPException(502, f"collect failed: {type(exc).__name__}: {exc}") from exc
        return CollectResponse(
            mode="sync",
            source=code,
            status=outcome.status,
            run_id=outcome.run_id,
            outcome=outcome.model_dump(),
        )
    try:
        from app.worker.tasks import collect_source_task

        task = collect_source_task.apply_async(args=[code, "api", force])
    except Exception as exc:
        logger.exception("cannot enqueue collect", extra={"source": code})
        raise HTTPException(503, f"очередь недоступна: {type(exc).__name__}: {exc}") from exc
    return CollectResponse(mode="async", source=code, status="queued", task_id=task.id)


@router.post(
    "/sources/collect",
    response_model=CollectResponse,
    dependencies=[Depends(require_write_access)],
    summary="Запустить сбор всех автособираемых источников",
)
def collect_all_sources(
    sync: bool = Query(False, description="true — ждать завершения"),
    force: bool = Query(False, description="Закрыть текущий/зависший запуск как failed и начать новый"),
    db: Session = Depends(get_db),
):
    if sync:
        outcomes, failures = collect_all(db, trigger="api", force=force)
        status = "success" if not failures else "partial"
        return CollectResponse(
            mode="sync",
            source="all",
            status=status,
            outcome={"outcomes": [item.model_dump() for item in outcomes], "failures": failures},
        )
    try:
        from app.worker.tasks import collect_all_task

        task = collect_all_task.apply_async(args=["api", force])
    except Exception as exc:
        raise HTTPException(503, f"очередь недоступна: {type(exc).__name__}: {exc}") from exc
    return CollectResponse(mode="async", source="all", status="queued", task_id=task.id)


@router.get("/tasks/{task_id}", response_model=TaskOut, summary="Статус Celery-задачи сбора")
def task_status(task_id: str):
    try:
        from app.worker.celery_app import celery_app

        result = celery_app.AsyncResult(task_id)
        state = result.state
        payload = None
        error = None
        if result.ready():
            try:
                payload = result.result if isinstance(result.result, dict) else {"value": str(result.result)}
            except Exception as exc:  # pragma: no cover - защита от битого backend
                error = f"{type(exc).__name__}: {exc}"
        return TaskOut(
            task_id=task_id,
            state=state,
            ready=result.ready(),
            successful=result.successful() if result.ready() else None,
            result=payload,
            error=error or (str(result.result) if state == "FAILURE" else None),
        )
    except Exception as exc:
        raise HTTPException(503, f"backend задач недоступен: {type(exc).__name__}: {exc}") from exc


@router.get("/parameters", response_model=list[ParameterOut], summary="Справочник параметров")
def list_parameters(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Parameter, func.count(Measurement.id).label("measurements"))
        .outerjoin(Measurement, Measurement.parameter == Parameter.code)
        .group_by(Parameter.code)
        .order_by(Parameter.category, Parameter.code)
    )
    return [
        ParameterOut(
            code=parameter.code,
            name=parameter.name,
            unit=parameter.unit,
            category=parameter.category,
            description=parameter.description,
            measurements=measurements,
        )
        for parameter, measurements in rows
    ]


@router.get("/collectors", summary="Коды источников для автосбора")
def collectors():
    return {"auto_collect": AUTO_COLLECT, "registered": sorted(REGISTRY)}
