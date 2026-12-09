from datetime import timedelta

from celery import Celery

from app.core.config import settings
from app.core.logging import setup_logging
from app.sources.rad import RadAirAdapter, RadIkavAdapter, RadRadiationAdapter, RadWaterAdapter

setup_logging(settings.log_level, settings.log_json)

celery_app = Celery(
    "georadar",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Europe/Minsk",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=60 * 30,
    task_soft_time_limit=60 * 25,
    result_expires=60 * 60 * 24,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 60 * 60},
    worker_hijack_root_logger=False,
    worker_send_task_events=True,
    task_send_sent_event=True,
    beat_schedule={
        "rad-radiation": {
            "task": "app.worker.tasks.collect_source",
            "args": [RadRadiationAdapter.code, "schedule"],
            "schedule": timedelta(minutes=RadRadiationAdapter.schedule_minutes),
        },
        "rad-air": {
            "task": "app.worker.tasks.collect_source",
            "args": [RadAirAdapter.code, "schedule"],
            "schedule": timedelta(minutes=RadAirAdapter.schedule_minutes),
        },
        "rad-ikav": {
            "task": "app.worker.tasks.collect_source",
            "args": [RadIkavAdapter.code, "schedule"],
            "schedule": timedelta(minutes=RadIkavAdapter.schedule_minutes),
        },
        "rad-water": {
            "task": "app.worker.tasks.collect_source",
            "args": [RadWaterAdapter.code, "schedule"],
            "schedule": timedelta(minutes=RadWaterAdapter.schedule_minutes),
        },
        "orsha-ecokarta": {
            "task": "app.worker.tasks.collect_source",
            "args": ["orsha_ecokarta", "schedule"],
            "schedule": timedelta(minutes=settings.orsha_collect_interval_minutes),
        },
        "prune-snapshots": {
            "task": "app.worker.tasks.prune_snapshots",
            "schedule": timedelta(hours=24),
        },
    },
)
