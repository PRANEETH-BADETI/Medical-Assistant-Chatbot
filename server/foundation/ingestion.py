import hashlib
from pathlib import PurePath
from time import time
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .assistant_models import AnswerCitation, ConversationMessage, DocumentChunk
from .models import Document, DocumentPage, LabResult, ProcessingJob
from .storage import MAX_FILE_BYTES, Storage


MAX_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024
FORMATS = {
    ".txt": ("text/plain", b""),
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}


def invalidate_generated_replies(db: Session, document_id: UUID) -> None:
    pages = select(DocumentPage.id).where(DocumentPage.document_id == document_id)
    linked = select(AnswerCitation.message_id).where(or_(
        AnswerCitation.lab_result_id.in_(select(LabResult.id).where(LabResult.page_id.in_(pages))),
        AnswerCitation.document_chunk_id.in_(select(DocumentChunk.id).where(DocumentChunk.page_id.in_(pages))),
    ))
    db.execute(update(ConversationMessage).where(
        ConversationMessage.id.in_(linked), ConversationMessage.answer_kind == "generated",
    ).values(answer_kind="source_removed", generated_reply=None, source_digest=None))


def inspect_upload(upload: UploadFile) -> tuple[str, str, str]:
    filename = upload.filename or ""
    if (
        not filename or len(filename) > 180 or filename != filename.strip()
        or any(char in "/\\:" or not char.isprintable() for char in filename)
    ):
        raise HTTPException(400, "Invalid filename")

    file_format = FORMATS.get(PurePath(filename).suffix.lower())
    if file_format is None:
        raise HTTPException(415, "Use a PDF, TXT, PNG or JPEG file")
    media_type, signature = file_format
    if upload.content_type not in (None, media_type, "application/octet-stream"):
        raise HTTPException(415, "File content type and extension do not match")

    head = upload.file.read(len(signature))
    if head != signature:
        raise HTTPException(415, "File signature and extension do not match")
    digest = hashlib.sha256(head)
    size = len(head)
    while chunk := upload.file.read(64 * 1024):
        size += len(chunk)
        if size > MAX_FILE_BYTES:
            raise HTTPException(413, "File is too large")
        digest.update(chunk)
    upload.file.seek(0)
    if media_type == "text/plain":
        try:
            text = upload.file.read().decode('utf-8-sig')
            if not text.strip() or any(ord(c) < 32 and c not in '\n\r\t' for c in text):
                raise ValueError()
        except (UnicodeError, ValueError):
            raise HTTPException(415, "Use a readable UTF-8 text file") from None
        finally:
            upload.file.seek(0)
    return filename, media_type, digest.hexdigest()


def save_document(db: Session, storage: Storage, patient_id: UUID, upload: UploadFile):
    filename, media_type, checksum = inspect_upload(upload)
    same_content = select(Document).where(
        Document.patient_id == patient_id, Document.sha256 == checksum
    )
    existing = db.scalar(same_content)
    if existing is None:
        document = Document(
            id=uuid4(), patient_id=patient_id, filename=filename, media_type=media_type, sha256=checksum
        )
        db.add(document)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(same_content)
            if existing is None:
                raise
        else:
            job = ProcessingJob(id=uuid4(), document_id=document.id)
            db.add(job)
            try:
                storage.save(document.id, upload.file)
            except OSError:
                db.rollback()
                raise HTTPException(503, "Private storage unavailable") from None
            db.commit()
            return document, job

    if existing.deleted_at is not None:
        raise HTTPException(409, "Original is being deleted")
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == existing.id))
    return existing, job


def purge_document(db: Session, storage: Storage, document_id: UUID) -> bool:
    document = db.scalar(
        select(Document)
        .where(Document.id == document_id, Document.deleted_at.is_not(None))
        .with_for_update()
    )
    if document is None:
        return True
    try:
        storage.delete(document.id)
    except OSError:
        return False
    db.delete(document)
    db.commit()
    return True


def clean_orphans(db: Session, storage: Storage) -> None:
    # The grace period gives an in-flight upload time to publish its database transaction.
    cutoff = time() - 900
    for document_id in storage.abandoned_candidates(cutoff):
        try:
            if db.get(Document, document_id) is None:
                storage.delete(document_id)
        except OSError:
            continue
