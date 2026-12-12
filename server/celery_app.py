import os
import logging
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from celery import Celery
from sqlalchemy import select, or_, and_
from time import time
from sqlalchemy.orm import sessionmaker

from .foundation.ingestion import clean_orphans, purge_document
from .foundation.database import create_database_engine
from .foundation.document_ai import DocumentAnalyzer
from .foundation.gemini import Gemini
from .foundation.groq import Groq
from .foundation.ollama import Ollama
from .foundation.models import Document
from .foundation.processing import jobs_to_dispatch, process_job
from .foundation.storage import configured_storage
from .foundation.semantic import configured_embedder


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
    engine = create_database_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, hide_parameters=True)
    storage = configured_storage(Path(os.getenv("STORAGE_ROOT", "var/vitaai")))
    return sessionmaker(engine), storage


@lru_cache(maxsize=1)
def worker_intelligence():
    model = os.getenv("GEMINI_DOCUMENT_MODEL")
    key = os.getenv("GEMINI_API_KEY")
    mode = os.getenv("AI_PROVIDER")
    staged = os.getenv("AI_SYNTHETIC_STAGING") == "1"
    analyzer = None
    if mode == "gemini" and (staged or os.getenv("GEMINI_SYNTHETIC_STAGING") == "1") and key and model:
        analyzer = DocumentAnalyzer(Gemini(key, model))
    if mode == "groq" and staged and os.getenv("GROQ_API_KEY"):
        analyzer = DocumentAnalyzer(Groq(os.environ["GROQ_API_KEY"], os.getenv("GROQ_DOCUMENT_MODEL", "qwen/qwen3.8-27b")))
    if mode == "ollama":
        analyzer = DocumentAnalyzer(Ollama(os.getenv("RAG_MODEL_URL", "http://127.0.0.1:11434"),
            os.getenv("OLLAMA_DOCUMENT_MODEL", "gemma3:4b"), os.getenv("OLLAMA_MODEL_REVISION", "")))
    embedder = configured_embedder(os.getenv("RAG_MODEL_URL", "http://127.0.0.1:11434"),
                                   os.getenv("SEMANTIC_MODEL", ""), os.getenv("SEMANTIC_MODEL_REVISION", ""))
    return embedder, analyzer


@celery.task(name="vitaai.process_document", soft_time_limit=300 if os.getenv("AI_PROVIDER")=="ollama" else 125,
             time_limit=330 if os.getenv("AI_PROVIDER")=="ollama" else 140)
def process(document_job_id: str):
    try:
        sessions, storage = worker_resources()
        embedder, analyzer = worker_intelligence()
        process_job(sessions, storage, UUID(document_job_id), embedder=embedder, analyze=analyzer)
    except Exception as error:
        # The database lease makes a failed transaction eligible again after expiry.
        logger.warning("Document processing interrupted (%s)", type(error).__name__)


@celery.task(name="vitaai.dispatch")
def dispatch():
    sessions, storage = worker_resources()
    from .foundation.models import PatientArtifact
    with sessions() as db:
        pending_insights=db.scalars(select(PatientArtifact.id).where(PatientArtifact.kind=='insight',
            or_(PatientArtifact.status=='pending',and_(PatientArtifact.status=='processing',PatientArtifact.payload['lease_until'].as_integer()<int(time())))).order_by(PatientArtifact.created_at.desc()).limit(2)).all()
    for identifier in pending_insights:
        insight.delay(str(identifier))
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
        from .foundation.demo import clean_demo_sessions
        clean_demo_sessions(db)


@celery.task(name="vitaai.insight", soft_time_limit=210 if os.getenv("AI_PROVIDER")=="ollama" else 55,
             time_limit=240 if os.getenv("AI_PROVIDER")=="ollama" else 65)
def insight(identifier: str):
    from .foundation.intelligence import refresh_insight
    sessions, _ = worker_resources()
    _, analyzer = worker_intelligence()
    provider = analyzer.provider if analyzer else None
    if provider and os.getenv('AI_PROVIDER') == 'gemini' and os.getenv('GEMINI_SUMMARY_MODEL'):
        provider = Gemini(os.environ['GEMINI_API_KEY'],os.environ['GEMINI_SUMMARY_MODEL'])
    refresh_insight(sessions,UUID(identifier), provider)
