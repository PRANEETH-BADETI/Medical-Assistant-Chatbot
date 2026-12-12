"""Single-worker demo runtime; PostgreSQL remains the durable work queue.

No Redis publication, Celery worker or beat is required in this mode. Existing
database claims/leases make interrupted work recoverable after a web restart.
Use one Uvicorn process and never run Celery against the same database alongside
this dispatcher. Free hosting only processes jobs while the instance is awake.
"""
import logging
from threading import Event, Thread
from time import monotonic, time

from sqlalchemy import and_, or_, select

from .ingestion import clean_orphans, purge_document
from .models import Document, PatientArtifact
from .processing import jobs_to_dispatch, process_job

logger = logging.getLogger(__name__)


def run_cycle(sessions, storage, embedder, analyzer, summary_provider):
    # Mark only the job we can run now; don't reserve an unbounded local backlog.
    for job_id in jobs_to_dispatch(sessions, limit=1):
        process_job(sessions, storage, job_id, embedder=embedder, analyze=analyzer)
    from .intelligence import refresh_insight
    with sessions() as db:
        insight_id = db.scalar(select(PatientArtifact.id).where(
            PatientArtifact.kind == "insight",
            or_(PatientArtifact.status == "pending", and_(
                PatientArtifact.status == "processing",
                PatientArtifact.payload["lease_until"].as_integer() < int(time()),
            )),
        ).order_by(PatientArtifact.created_at).limit(1))
    if insight_id:
        refresh_insight(sessions, insight_id, summary_provider)
    with sessions() as db:
        deleted = db.scalars(select(Document.id).where(
            Document.deleted_at.is_not(None)
        ).order_by(Document.deleted_at).limit(5)).all()
    for document_id in deleted:
        with sessions() as db:
            purge_document(db, storage, document_id)


class WebJobRunner:
    def __init__(self):
        self.stopping = Event()
        self.thread = Thread(target=self._run, name="vitaai-jobs", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        # Bounded shutdown; a killed in-flight attempt is retried after its lease.
        self.stopping.set()
        self.thread.join(timeout=2)

    def _run(self):
        # Reuse the configured task providers, not Celery's broker/dispatch path.
        from server.celery_app import worker_resources, worker_intelligence
        from .gemini import Gemini
        import os
        last_cleanup = monotonic()
        while not self.stopping.is_set():
            try:
                sessions, storage = worker_resources()
                embedder, analyzer = worker_intelligence()
                summary = analyzer.provider if analyzer else None
                if summary and os.getenv("AI_PROVIDER") == "gemini" and os.getenv("GEMINI_SUMMARY_MODEL"):
                    summary = Gemini(os.environ["GEMINI_API_KEY"], os.environ["GEMINI_SUMMARY_MODEL"])
                run_cycle(sessions, storage, embedder, analyzer, summary)
                if monotonic() - last_cleanup >= 300:
                    with sessions() as db:
                        clean_orphans(db, storage)
                        from .demo import clean_demo_sessions
                        clean_demo_sessions(db)
                    last_cleanup = monotonic()
            except Exception as error:
                logger.warning("Embedded job cycle interrupted (%s)", type(error).__name__)
            self.stopping.wait(5)
