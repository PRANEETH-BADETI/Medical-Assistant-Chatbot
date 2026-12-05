import os
import logging
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from celery import Celery
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from .foundation.ingestion import clean_orphans, purge_document
from .foundation.models import Document
from .foundation.processing import jobs_to_dispatch, process_job
from .foundation.storage import LocalStorage


celery = Celery("vitaai", broker=os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))
celery.conf.update(
    accept_content=["json"],
    task_serializer="json",
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_transport_options={"socket_timeout": 3, "socket_connect_timeout": 3},
    beat_schedule={
        "dispatch-private-jobs": {"task": "vitaai.dispatch", "schedule": 10.0},
        "clean-abandoned-originals": {"task": "vitaai.clean_orphans", "schedule": 300.0},
    },
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def worker_resources():
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, hide_parameters=True)
    storage = LocalStorage(Path(os.getenv("STORAGE_ROOT", "var/vitaai")))
    return sessionmaker(engine), storage


@celery.task(name="vitaai.process_document", soft_time_limit=95, time_limit=110)
def process(document_job_id: str):
    try:
        sessions, storage = worker_resources()
        process_job(sessions, storage, UUID(document_job_id))
    except Exception as error:
        # The database lease makes a failed transaction eligible again after expiry.
        logger.warning("Document processing interrupted (%s)", type(error).__name__)


@celery.task(name="vitaai.dispatch")
def dispatch():
    sessions, storage = worker_resources()
    for job_id in jobs_to_dispatch(sessions):
        process.apply_async(args=[str(job_id)], retry=False)

    with sessions() as db:
        deleted_ids = db.scalars(
            select(Document.id).where(Document.deleted_at.is_not(None))
            .order_by(Document.deleted_at).limit(50)
        ).all()
    for document_id in deleted_ids:
        with sessions() as db:
            purge_document(db, storage, document_id)


@celery.task(name="vitaai.clean_orphans")
def cleanup_orphans():
    sessions, storage = worker_resources()
    with sessions() as db:
        clean_orphans(db, storage)
