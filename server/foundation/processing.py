import logging
import os
from dataclasses import dataclass
from time import time
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from .assistant_models import DocumentChunk
from .answering import SelectionError, ModelUnavailable
from .embeddings import page_passages, vector_literal
from .extraction import Extraction, ExtractionError, extract_document
from .ingestion import invalidate_generated_replies
from .models import Document, DocumentPage, LabResult, ProcessingJob
from .storage import Storage


logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LEASE_SECONDS = 360 if os.getenv("AI_PROVIDER")=="ollama" else 160
DISPATCH_GRACE_SECONDS = 30


@dataclass(frozen=True)
class Attempt:
    document_id: UUID
    token: UUID
    media_type: str


def lock_document(db: Session, job_id: UUID) -> Document | None:
    return db.scalar(
        select(Document)
        .join(ProcessingJob, ProcessingJob.document_id == Document.id)
        .where(
            ProcessingJob.id == job_id, Document.deleted_at.is_(None),
            Document.media_type.is_not(None),
        )
        .with_for_update(of=Document)
    )


def claim(sessions: sessionmaker, job_id: UUID) -> Attempt | None:
    now = int(time())
    with sessions.begin() as db:
        document = lock_document(db, job_id)
        if document is None:
            return None
        job = db.get(ProcessingJob, job_id)
        if job.status not in ("queued", "processing") or job.lease_until > now:
            return None
        if job.attempts >= MAX_ATTEMPTS:
            document.status = job.status = "failed"
            job.error = "interrupted"
            job.attempt_id = None
            return None
        token = uuid4()
        document.status = job.status = "processing"
        job.attempt_id = token
        job.attempts += 1
        job.lease_until = now + LEASE_SECONDS
        job.error = None
        return Attempt(document.id, token, document.media_type or "")


def persist_extraction(db: Session, document: Document, result: Extraction, semantic=None) -> None:
    prior_pages = select(DocumentPage.id).where(DocumentPage.document_id == document.id).limit(1)
    if db.scalar(prior_pages) is not None:
        if result.analysis and result.analysis.get("retryable"):
            document.analysis = result.analysis
            return
        invalidate_generated_replies(db, document.id)
        db.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))
    document.kind = result.kind
    from .normalization import report_day
    document.report_date = report_day(result.report_date)
    document.analysis = {**(result.analysis or {}), "original_report_date":result.report_date}
    page_ids = {}
    for page in result.pages:
        page_id = uuid4()
        page_ids[page.number] = page_id
        db.add(DocumentPage(
            id=page_id, document_id=document.id, number=page.number,
            text=page.text, method=page.method, uncertain=page.uncertain,
        ))
    db.flush()
    for page in result.pages:
        if result.kind in ("imaging_film", "unreadable"):
            break
        for position, passage in enumerate(page_passages(page.text)):
            db.add(DocumentChunk(
                page_id=page_ids[page.number], position=position, text=passage,
                embedding=vector_literal(passage),
                semantic_model=semantic[0] if semantic and passage in semantic[1] else None,
                semantic_embedding=semantic[1].get(passage) if semantic else None,
            ))
    for number, source_text, values, uncertain in result.results:
        db.add(LabResult(
            page_id=page_ids[number], source_text=source_text,
            extracted=values, uncertain=uncertain,
        ))


def finish(
    sessions: sessionmaker, job_id: UUID, attempt: Attempt,
    result: Extraction | None, error: ExtractionError | None, semantic=None,
) -> None:
    with sessions.begin() as db:
        document = lock_document(db, job_id)
        if document is None:
            return
        job = db.get(ProcessingJob, job_id)
        if job.attempt_id != attempt.token or job.status != "processing":
            return
        job.attempt_id = None
        job.lease_until = 0
        if error is not None:
            job.error = error.code
            if error.retryable and job.attempts < MAX_ATTEMPTS:
                job.status = "queued"
                job.dispatch_after = job.lease_until = int(time()) + 10 * job.attempts
            else:
                job.status = "failed"
        elif result is not None:
            persist_extraction(db, document, result, semantic)
            from .intelligence import queue_insight
            queue_insight(db, document.patient_id)
            job.status = "needs_review" if result.needs_review else "ready"
        document.status = job.status


def process_job(sessions: sessionmaker, storage: Storage, job_id: UUID, *, embedder=None, analyze=None) -> None:
    attempt = claim(sessions, job_id)
    if attempt is None:
        return
    try:
        with storage.materialize(attempt.document_id) as path:
            result = extract_document(path, attempt.media_type)
            if analyze:
                result = analyze(path, attempt.media_type, result)
    except ExtractionError as error:
        finish(sessions, job_id, attempt, None, error)
    except Exception as error:
        logger.warning("Unexpected extraction error (%s)", type(error).__name__)
        finish(sessions, job_id, attempt, None, ExtractionError("processing_error", retryable=True))
    else:
        semantic = None
        if embedder:
            passages = list(dict.fromkeys(passage for page in result.pages for passage in page_passages(page.text)))[:40]
            try:
                vectors = embedder.literals(passages) if passages else []
                semantic = embedder.model_id, dict(zip(passages, vectors, strict=True))
            except (SelectionError, ModelUnavailable) as error:
                logger.warning("Semantic indexing will require backfill (%s)", type(error).__name__)
        finish(sessions, job_id, attempt, result, None, semantic)


def jobs_to_dispatch(sessions: sessionmaker, limit: int = 50) -> list[UUID]:
    now = int(time())
    with sessions.begin() as db:
        jobs = db.scalars(
            select(ProcessingJob)
            .join(Document, ProcessingJob.document_id == Document.id)
            .where(
                Document.deleted_at.is_(None),
                Document.media_type.is_not(None),
                ProcessingJob.status.in_(("queued", "processing")),
                ProcessingJob.lease_until <= now,
                ProcessingJob.dispatch_after <= now,
            )
            .order_by(ProcessingJob.dispatch_after, ProcessingJob.id)
            .limit(limit)
            .with_for_update(of=ProcessingJob, skip_locked=True)
        ).all()
        for job in jobs:
            job.dispatch_after = now + DISPATCH_GRACE_SECONDS
        return [job.id for job in jobs]
