import logging

from app.core.db import SessionLocal
from app.services.collections import CollectionInProgress, collect_all, run_collection
from app.services.snapshots import prune_snapshots
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.collect_source",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def collect_source_task(self, source: str, trigger: str = "schedule", force: bool = False):
    try:
        with SessionLocal() as db:
            outcome = run_collection(
                db,
                source,
                trigger=trigger,
                task_id=self.request.id,
                force=force,
            )
        return outcome.model_dump()
    except CollectionInProgress as exc:
        logger.warning("collection already running", extra={"source": source, "run_id": exc.run_id})
        return {"skipped": True, "reason": str(exc), "source": source, "run_id": exc.run_id}
    except Exception:
        logger.exception("celery collect failed", extra={"source": source})
        raise


@celery_app.task(name="app.worker.tasks.collect_all")
def collect_all_task(trigger: str = "schedule", force: bool = False):
    with SessionLocal() as db:
        outcomes, failures = collect_all(db, trigger=trigger, force=force)
    return {
        "outcomes": [item.model_dump() for item in outcomes],
        "failures": failures,
    }


@celery_app.task(name="app.worker.tasks.prune_snapshots")
def prune_snapshots_task(retention_days: int | None = None):
    with SessionLocal() as db:
        deleted = prune_snapshots(db, retention_days)
    return {"deleted": deleted}
