"""Сырые снимки ответов источников (gzip в PostgreSQL).

Нужны, чтобы:
* не потерять данные, которые ещё не разобраны адаптером;
* видеть, как менялся источник;
* дедуплицировать одинаковые ответы по SHA-256.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import SourceSnapshot

logger = logging.getLogger(__name__)

# Наборы, для которых снимок — единственная структурированная копия
# (нет таблицы измерений), поэтому они не удаляются ретеншеном.
RETAINED_DATASETS = {"orsha-ap-substances"}


def infer_item_count(content: bytes) -> int | None:
    """Пытается посчитать элементы ответа без знания конкретного адаптера."""
    stripped = content.lstrip()
    if stripped.startswith((b"{", b"[")):
        try:
            payload = json.loads(content)
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("nodes"), list):
            return len(payload["nodes"])
        if isinstance(payload, list):
            return len(payload)
    if b"<item" in content:
        return len(re.findall(rb"<item(?:\s|>)", content))
    return None


def save_snapshot(
    db: Session,
    *,
    source: str,
    dataset: str,
    url: str | None,
    content: bytes,
    item_count: int | None = None,
) -> str:
    if not content:
        return ""
    digest = hashlib.sha256(content).hexdigest()
    now = datetime.now(UTC)
    payload = gzip.compress(content, compresslevel=6) if settings.store_raw_snapshots else None
    resolved_count = item_count if item_count is not None else infer_item_count(content)
    stmt = insert(SourceSnapshot).values(
        source=source,
        dataset=dataset,
        url=url,
        fetched_at=now,
        sha256=digest,
        size_bytes=len(content),
        item_count=resolved_count,
        payload=payload,
        last_seen_at=now,
        seen_count=1,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_source_snapshots_source_dataset_sha",
        set_={
            "last_seen_at": now,
            "seen_count": SourceSnapshot.seen_count + 1,
            "item_count": func.coalesce(stmt.excluded.item_count, SourceSnapshot.item_count),
        },
    )
    db.execute(stmt)
    db.commit()
    logger.debug("snapshot saved", extra={"source": source, "dataset": dataset, "sha256": digest[:12]})
    return digest


def make_sink(db: Session):
    """Возвращает callback, который адаптеры вызывают после каждого HTTP-ответа."""

    def sink(**kwargs) -> str:
        return save_snapshot(db, **kwargs)

    return sink


def prune_snapshots(db: Session, retention_days: int | None = None) -> int:
    days = retention_days if retention_days is not None else settings.snapshot_retention_days
    cutoff = datetime.now(UTC) - timedelta(days=days)
    result = db.execute(
        delete(SourceSnapshot).where(
            SourceSnapshot.last_seen_at < cutoff,
            SourceSnapshot.dataset.notin_(RETAINED_DATASETS),
        )
    )
    db.commit()
    return result.rowcount or 0


def snapshot_stats(db: Session) -> list[dict]:
    rows = db.execute(
        select(
            SourceSnapshot.source,
            SourceSnapshot.dataset,
            func.count(SourceSnapshot.id).label("snapshots"),
            func.sum(SourceSnapshot.size_bytes).label("bytes"),
            func.max(SourceSnapshot.last_seen_at).label("last_seen_at"),
        )
        .group_by(SourceSnapshot.source, SourceSnapshot.dataset)
        .order_by(SourceSnapshot.source, SourceSnapshot.dataset)
    )
    return [dict(row._mapping) for row in rows]
