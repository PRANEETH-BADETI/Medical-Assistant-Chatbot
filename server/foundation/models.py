from time import time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, ForeignKey, Integer, JSON, String, Text,
    UniqueConstraint, Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "vitaai_accounts"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class BrowserSession(Base):
    __tablename__ = "vitaai_browser_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("vitaai_accounts.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time()))
    demo_profile_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("vitaai_patient_profiles.id", ondelete="CASCADE")
    )


class SignupChallenge(Base):
    __tablename__ = "vitaai_signup_challenges"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    nonce: Mapped[UUID] = mapped_column(Uuid, default=uuid4)
    password_hash: Mapped[str] = mapped_column(String(255))
    code_digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(BigInteger)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)


class PatientProfile(Base):
    __tablename__ = "vitaai_patient_profiles"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_accounts.id", ondelete="CASCADE"), index=True
    )
    display_name: Mapped[str] = mapped_column(String(80), default="My health")
    data_source: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time()))
    archived_at: Mapped[int | None] = mapped_column(BigInteger)


class Document(Base):
    __tablename__ = "vitaai_documents"
    __table_args__ = (
        UniqueConstraint("patient_id", "sha256", name="uq_vitaai_document_content"),
        CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed', 'needs_review')",
            name="ck_vitaai_document_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    patient_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_patient_profiles.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    sha256: Mapped[str | None] = mapped_column(String(64))
    media_type: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str | None] = mapped_column(String(24))
    report_date: Mapped[str | None] = mapped_column(String(40))
    uploaded_at: Mapped[int | None] = mapped_column(BigInteger, default=lambda: int(time()))
    analysis: Mapped[dict | None] = mapped_column(JSON)
    deleted_at: Mapped[int | None] = mapped_column(BigInteger)


class ProcessingJob(Base):
    __tablename__ = "vitaai_processing_jobs"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_vitaai_document_job"),
        CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed', 'needs_review')",
            name="ck_vitaai_job_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_documents.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    dispatch_after: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    lease_until: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    attempt_id: Mapped[UUID | None] = mapped_column(Uuid)


class DocumentPage(Base):
    __tablename__ = "vitaai_document_pages"
    __table_args__ = (UniqueConstraint("document_id", "number", name="uq_vitaai_page_number"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_documents.id", ondelete="CASCADE")
    )
    number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(8))
    uncertain: Mapped[bool] = mapped_column(Boolean)


class LabResult(Base):
    __tablename__ = "vitaai_lab_results"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    page_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_document_pages.id", ondelete="CASCADE"), index=True
    )
    source_text: Mapped[str] = mapped_column(Text)
    extracted: Mapped[dict] = mapped_column(JSON)
    correction: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    uncertain: Mapped[bool] = mapped_column(Boolean)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class PatientArtifact(Base):
    """Versioned derived content; pending insights also form a durable work queue."""
    __tablename__ = "vitaai_patient_artifacts"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("vitaai_accounts.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[UUID | None] = mapped_column(ForeignKey("vitaai_patient_profiles.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    source_digest: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time()))


class AIBudget(Base):
    __tablename__ = "vitaai_ai_budgets"
    id: Mapped[str] = mapped_column(String(100),primary_key=True)
    limit_micro: Mapped[int] = mapped_column(BigInteger)
    reserved_micro: Mapped[int] = mapped_column(BigInteger,default=0)
    calls: Mapped[int] = mapped_column(Integer,default=0)
