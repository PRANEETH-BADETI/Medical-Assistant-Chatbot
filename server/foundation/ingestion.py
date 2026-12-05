import hashlib
from pathlib import PurePath
from time import time
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Document, ProcessingJob
from .storage import LocalStorage


MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024
FORMATS = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
}


def inspect_upload(upload: UploadFile) -> tuple[str, str, str]:
    filename = upload.filename or ""
    if (
        not filename or len(filename) > 180 or filename != filename.strip()
        or any(char in "/\\:" or not char.isprintable() for char in filename)
    ):
        raise HTTPException(400, "Invalid filename")

    file_format = FORMATS.get(PurePath(filename).suffix.lower())
    if file_format is None:
        raise HTTPException(415, "Use a PDF, PNG or JPEG file")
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
    return filename, media_type, digest.hexdigest()


def save_document(db: Session, storage: LocalStorage, patient_id: UUID, upload: UploadFile):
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


def purge_document(db: Session, storage: LocalStorage, document_id: UUID) -> bool:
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


def clean_orphans(db: Session, storage: LocalStorage) -> None:
    # The grace period gives an in-flight upload time to publish its database transaction.
    cutoff = time() - 900
    for path in storage.root.iterdir():
        try:
            if not path.is_file() or path.stat().st_mtime >= cutoff:
                continue
            if path.name.startswith(".upload-"):
                path.unlink(missing_ok=True)
            elif len(path.name) == 32 and db.get(Document, UUID(hex=path.name)) is None:
                path.unlink(missing_ok=True)
        except (ValueError, OSError):
            continue
