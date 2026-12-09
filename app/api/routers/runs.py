from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import Page, RunOut
from app.core.db import get_db
from app.models import CollectionRun

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("", response_model=Page[RunOut], summary="История запусков сбора")
def list_runs(
    source: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(CollectionRun)
    count_stmt = select(func.count(CollectionRun.id))
    if source:
        stmt = stmt.where(CollectionRun.source == source)
        count_stmt = count_stmt.where(CollectionRun.source == source)
    if status:
        stmt = stmt.where(CollectionRun.status == status)
        count_stmt = count_stmt.where(CollectionRun.status == status)
    rows = db.scalars(
        stmt.order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc()).limit(limit).offset(offset)
    ).all()
    total = db.scalar(count_stmt) or 0
    return Page(total=total, limit=limit, offset=offset, items=rows)


@router.get("/{run_id}", response_model=RunOut, summary="Один запуск сбора")
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(CollectionRun, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run
