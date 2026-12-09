import gzip

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.api.schemas import Page, SnapshotOut
from app.core.db import get_db
from app.models import SourceSnapshot

router = APIRouter(prefix="/snapshots", tags=["snapshots"])


@router.get("", response_model=Page[SnapshotOut], summary="Сырые снимки ответов источников")
def list_snapshots(
    source: str | None = Query(None),
    dataset: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(SourceSnapshot)
    count_stmt = select(func.count(SourceSnapshot.id))
    if source:
        stmt = stmt.where(SourceSnapshot.source == source)
        count_stmt = count_stmt.where(SourceSnapshot.source == source)
    if dataset:
        stmt = stmt.where(SourceSnapshot.dataset == dataset)
        count_stmt = count_stmt.where(SourceSnapshot.dataset == dataset)
    rows = db.scalars(
        stmt.options(defer(SourceSnapshot.payload))
        .order_by(SourceSnapshot.fetched_at.desc(), SourceSnapshot.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(count_stmt) or 0
    return Page(total=total, limit=limit, offset=offset, items=rows)


@router.get("/{snapshot_id}", response_model=SnapshotOut, summary="Метаданные снимка")
def get_snapshot(snapshot_id: int, db: Session = Depends(get_db)):
    snapshot = db.scalar(
        select(SourceSnapshot).options(defer(SourceSnapshot.payload)).where(SourceSnapshot.id == snapshot_id)
    )
    if snapshot is None:
        raise HTTPException(404, "snapshot not found")
    return snapshot


@router.get("/{snapshot_id}/raw", summary="Распакованный сырой ответ источника")
def get_snapshot_raw(snapshot_id: int, db: Session = Depends(get_db)):
    snapshot = db.get(SourceSnapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, "snapshot not found")
    if not snapshot.payload:
        raise HTTPException(409, "payload не сохранён (STORE_RAW_SNAPSHOTS=false)")
    content = gzip.decompress(snapshot.payload)
    dataset = snapshot.dataset.lower()
    if dataset.endswith(".xml"):
        media_type = "application/xml; charset=utf-8"
    elif dataset.endswith(".json") or dataset in {
        "monitoring_aa_orsha", "ala_place", "lca_place", "saemission-orsha",
        "ac_air_place", "monitoring_aas_orsha", "ac_air_place_substances",
        "orsha-ap-substances",
    }:
        media_type = "application/json; charset=utf-8"
    else:
        # HTML виджетов отдаём как текст: не исполняем чужие скрипты на origin API.
        media_type = "text/plain; charset=utf-8"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
