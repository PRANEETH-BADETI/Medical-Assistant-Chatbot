from time import time
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_, select

from .assistant_models import Conversation, ConversationMessage
from .dependencies import CurrentAccount, Database
from .extraction import lab_values
from .ingestion import MAX_REQUEST_BYTES, invalidate_generated_replies, purge_document, save_document
from .models import Document, DocumentPage, LabResult, PatientProfile, ProcessingJob
from .storage import SupabaseStorage
from .trends import series as trend_series


router = APIRouter(tags=["records"])


def owned_documents(account_id: UUID):
    return (
        select(Document)
        .join(PatientProfile, Document.patient_id == PatientProfile.id)
        .where(PatientProfile.account_id == account_id, Document.deleted_at.is_(None))
    )


def document_response(document: Document):
    return {
        "id": document.id, "filename": document.filename, "status": document.status,
        "media_type": document.media_type, "kind": document.kind, "report_date": document.report_date,
        "uploaded_at": document.uploaded_at,
        "analysis_status": (document.analysis or {}).get("status"),
    }


def job_response(record: ProcessingJob):
    return {
        "id": record.id, "document_id": record.document_id, "status": record.status,
        "error": record.error, "attempts": record.attempts,
    }


def require_document(db: Database, account: CurrentAccount, document_id: UUID, *, lock=False) -> Document:
    statement = owned_documents(account.id).where(Document.id == document_id)
    if lock:
        statement = statement.with_for_update(of=Document)
    document = db.scalar(statement)
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


@router.get("/overview")
def overview(db: Database, account: CurrentAccount):
    reports = owned_documents(account.id).where(Document.status != "failed").subquery()
    counts = dict(db.execute(select(reports.c.status, func.count()).group_by(reports.c.status)).all())
    eligible = reports.c.status.in_(("ready", "needs_review"))
    report_ready = and_(eligible, func.coalesce(reports.c.kind, "unknown").notin_(("imaging_film", "unreadable")))
    categories = dict(db.execute(
        select(func.coalesce(reports.c.kind, "unknown"), func.count()).where(eligible)
        .group_by(func.coalesce(reports.c.kind, "unknown")),
    ).all())
    analyzed = db.scalar(select(func.count()).select_from(reports).where(report_ready))
    reviews = db.scalar(select(func.count()).select_from(reports).where(report_ready, reports.c.status == "needs_review"))
    rows = (
        select(LabResult, DocumentPage.number, reports.c.filename, reports.c.uploaded_at, reports.c.id)
        .select_from(LabResult.__table__.join(DocumentPage.__table__, LabResult.page_id == DocumentPage.id)
                     .join(reports, reports.c.id == DocumentPage.document_id)).where(eligible)
    )
    correction = LabResult.correction["range_flag"].as_string()
    uncertain = and_(LabResult.uncertain.is_(True), correction.is_(None))
    flag = case((uncertain, "indeterminate"),
                else_=func.coalesce(correction, LabResult.extracted["range_flag"].as_string(), "unavailable"))
    lab_counts = dict(db.execute(rows.with_only_columns(flag, func.count()).group_by(flag)).all())
    findings = db.execute(rows.where(flag.in_(("above", "below")))
                          .order_by(reports.c.uploaded_at.desc().nulls_last(), LabResult.id).limit(6)).all()
    latest = db.execute(
        select(reports.c.id, reports.c.filename, reports.c.analysis)
        .where(report_ready, reports.c.analysis["summary"].as_string().is_not(None))
        .order_by(reports.c.report_date.desc().nulls_last(), reports.c.uploaded_at.desc().nulls_last(), reports.c.id).limit(1),
    ).first()
    conversations = db.scalar(select(func.count()).select_from(Conversation).where(
        Conversation.account_id == account.id,
    ))
    return {
        "trends": trend_series(db, account.id),
        "reports": sum(counts.values()),
        "processing": counts.get("queued", 0) + counts.get("processing", 0),
        "conversations": conversations,
        "analyzed": analyzed,
        "needs_review": reviews,
        "results": sum(lab_counts.values()),
        "within": lab_counts.get("within", 0),
        "above": lab_counts.get("above", 0),
        "below": lab_counts.get("below", 0),
        "unclassified": lab_counts.get("unavailable", 0) + lab_counts.get("indeterminate", 0),
        "categories": categories,
        "latest_summary": {"document_id": latest[0], "filename": latest[1], "text": latest[2]["summary"]} if latest else None,
        "findings": [{**lab_response(result, page), "filename": filename, "document_id": identifier}
                     for result, page, filename, _, identifier in findings],
    }


@router.get("/documents")
def documents(
    db: Database, account: CurrentAccount, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    q: Annotated[str, Query(max_length=255)] = "",
    status: Literal["queued", "processing", "ready", "failed", "needs_review"] | None = None,
):
    statement = owned_documents(account.id)
    if q.strip():
        statement = statement.where(Document.filename.icontains(q.strip(), autoescape=True))
    if status:
        statement = statement.where(Document.status == status)
    statement = statement.order_by(Document.uploaded_at.desc().nulls_last(), Document.id).offset(offset).limit(limit)
    return [document_response(document) for document in db.scalars(statement)]


@router.post("/documents", status_code=202, max_body_size=MAX_REQUEST_BYTES)
def upload(request: Request, db: Database, account: CurrentAccount, file: Annotated[UploadFile, File()]):
    patient_id = db.scalar(select(PatientProfile.id).where(PatientProfile.account_id == account.id))
    if patient_id is None:
        raise HTTPException(409, "Patient profile unavailable")
    document, job = save_document(db, request.app.state.storage, patient_id, file)
    return {"document": document_response(document), "job": job_response(job)}


@router.get("/documents/{document_id}")
def document(document_id: UUID, db: Database, account: CurrentAccount):
    record = require_document(db, account, document_id)
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == record.id))
    return {**document_response(record), "job": job_response(job) if job else None}


@router.get("/documents/{document_id}/download")
def download(document_id: UUID, request: Request, db: Database, account: CurrentAccount):
    record = require_document(db, account, document_id)
    storage = request.app.state.storage
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if isinstance(storage, SupabaseStorage):
        try:
            content = storage.read(record.id)
        except FileNotFoundError:
            raise HTTPException(404, "Original file unavailable") from None
        except OSError:
            raise HTTPException(503, "Private storage unavailable") from None
        headers["Content-Disposition"] = f"attachment; filename*=utf-8''{quote(record.filename, safe='')}"
        return Response(content, media_type="application/octet-stream", headers=headers)
    path = storage.path(record.id)
    if not path.is_file():
        raise HTTPException(404, "Original file unavailable")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=record.filename,
        headers=headers,
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: UUID, request: Request, db: Database, account: CurrentAccount):
    record = require_document(db, account, document_id, lock=True)
    record.deleted_at = int(time())
    from .intelligence import queue_insight
    queue_insight(db,record.patient_id)
    invalidate_generated_replies(db, document_id)
    db.commit()
    purged = purge_document(db, request.app.state.storage, document_id)
    return Response(status_code=204 if purged else 202)


def lab_response(record: LabResult, page: int):
    return {
        "id": record.id,
        "page": page,
        "source_text": record.source_text,
        "extracted": record.extracted,
        "uncertain": record.uncertain,
        "correction": record.correction,
        "version": record.version,
    }


@router.get("/documents/{document_id}/extraction")
def extraction(document_id: UUID, db: Database, account: CurrentAccount):
    record = require_document(db, account, document_id)
    pages = db.scalars(
        select(DocumentPage).where(DocumentPage.document_id == record.id).order_by(DocumentPage.number)
    ).all()
    rows = db.execute(
        select(LabResult, DocumentPage.number)
        .join(DocumentPage)
        .where(DocumentPage.document_id == record.id)
        .order_by(DocumentPage.number, LabResult.id)
    ).all()
    return {
        "document": document_response(record),
        "analysis": record.analysis,
        "can_retry_analysis": not rows and incomplete_analysis(record),
        "pages": [
            {"number": page.number, "text": page.text, "method": page.method, "uncertain": page.uncertain}
            for page in pages
        ],
        "results": [lab_response(result, number) for result, number in rows],
    }


class LabCorrection(BaseModel):
    version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=160)
    value: str = Field(min_length=1, max_length=160)
    unit: str | None = Field(default=None, max_length=160)
    reference: str | None = Field(default=None, max_length=160)


@router.patch("/documents/{document_id}/results/{result_id}")
def correct_result(
    document_id: UUID, result_id: UUID, payload: LabCorrection, db: Database, account: CurrentAccount
):
    record = require_document(db, account, document_id, lock=True)
    row = db.execute(
        select(LabResult, DocumentPage.number).join(DocumentPage).where(
            LabResult.id == result_id, DocumentPage.document_id == document_id
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Result not found")
    result, page = row
    if result.version != payload.version:
        raise HTTPException(409, "Result changed, reload before correcting it")
    name, value = payload.name.strip(), payload.value.strip()
    if not name or not value:
        raise HTTPException(422, "Result name and value are required")
    result.correction = lab_values(
        name, value, (payload.unit or "").strip() or None, (payload.reference or "").strip() or None
    )
    result.version += 1
    from .intelligence import queue_insight
    queue_insight(db,record.patient_id)
    invalidate_generated_replies(db, document_id)
    if record.analysis and record.analysis.get("summary"):
        record.analysis = {**record.analysis, "summary": None,
                           "note": "The summary was invalidated after an extraction correction."}
    db.commit()
    return lab_response(result, page)


def require_job(job_id: UUID, db: Database, account: CurrentAccount, *, lock=False):
    statement = (
        select(ProcessingJob)
        .join(Document, ProcessingJob.document_id == Document.id)
        .join(PatientProfile, Document.patient_id == PatientProfile.id)
        .where(
            ProcessingJob.id == job_id, PatientProfile.account_id == account.id,
            Document.deleted_at.is_(None),
        )
    )
    if lock:
        statement = statement.with_for_update(of=Document)
    record = db.scalar(statement)
    if record is None:
        raise HTTPException(404, "Job not found")
    if lock:
        db.refresh(record)
    return record


@router.get("/jobs/{job_id}")
def job(job_id: UUID, db: Database, account: CurrentAccount):
    return job_response(require_job(job_id, db, account))


def incomplete_analysis(document: Document) -> bool:
    if document.status not in ("ready", "needs_review") or not document.media_type:
        return False
    analysis = document.analysis
    return analysis is None or analysis.get("retryable") is True or (
        analysis.get("status") == "partially_analyzed"
        and analysis.get("note") == "AI extraction was unavailable. Parser results are shown."
    )


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry(job_id: UUID, db: Database, account: CurrentAccount):
    record = require_job(job_id, db, account, lock=True)
    if record.status not in ("queued", "processing"):
        document = db.get(Document, record.document_id)
        if document.media_type is None:
            raise HTTPException(409, "Document is missing processing metadata")
        if record.status != "failed":
            existing_results = select(LabResult.id).join(DocumentPage).where(DocumentPage.document_id == document.id)
            if not incomplete_analysis(document) or db.scalar(existing_results.limit(1)) is not None:
                raise HTTPException(409, "This report has no analysis to retry")
        record.status = document.status = "queued"
        record.attempts = record.dispatch_after = record.lease_until = 0
        record.attempt_id = record.error = None
        db.commit()
    return job_response(record)
