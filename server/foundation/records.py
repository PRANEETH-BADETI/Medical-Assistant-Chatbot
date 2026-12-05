from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select

from .dependencies import CurrentAccount, Database
from .models import Document, PatientProfile, ProcessingJob


router = APIRouter(tags=["records"])


def owned_documents(account_id: UUID):
    return (
        select(Document)
        .join(PatientProfile, Document.patient_id == PatientProfile.id)
        .where(PatientProfile.account_id == account_id)
    )


def document_response(document: Document):
    return {"id": document.id, "filename": document.filename, "status": document.status}


def require_document(db: Database, account: CurrentAccount, document_id: UUID) -> Document:
    document = db.scalar(owned_documents(account.id).where(Document.id == document_id))
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


@router.get("/documents")
def documents(db: Database, account: CurrentAccount):
    statement = owned_documents(account.id).order_by(Document.id).limit(100)
    return [document_response(document) for document in db.scalars(statement)]


@router.get("/documents/{document_id}")
def document(document_id: UUID, db: Database, account: CurrentAccount):
    return document_response(require_document(db, account, document_id))


@router.get("/documents/{document_id}/download")
def download(document_id: UUID, request: Request, db: Database, account: CurrentAccount):
    record = require_document(db, account, document_id)
    path = request.app.state.storage.path(record.id)
    if not path.is_file():
        raise HTTPException(404, "Original file unavailable")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=record.filename,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/jobs/{job_id}")
def job(job_id: UUID, db: Database, account: CurrentAccount):
    record = db.scalar(
        select(ProcessingJob)
        .join(Document, ProcessingJob.document_id == Document.id)
        .join(PatientProfile, Document.patient_id == PatientProfile.id)
        .where(ProcessingJob.id == job_id, PatientProfile.account_id == account.id)
    )
    if record is None:
        raise HTTPException(404, "Job not found")
    return {"id": record.id, "document_id": record.document_id, "status": record.status}
