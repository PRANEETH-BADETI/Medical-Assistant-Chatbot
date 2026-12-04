"""Create patient-owned accounts, documents and processing jobs."""

import sqlalchemy as sa
from alembic import op


revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None
STATES = "('queued', 'processing', 'ready', 'failed', 'needs_review')"


def upgrade():
    if op.get_context().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "vitaai_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "vitaai_signup_challenges",
        sa.Column("email", sa.String(254), primary_key=True),
        sa.Column("nonce", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
    )
    op.create_table(
        "vitaai_patient_profiles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("vitaai_accounts.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
    )
    op.create_table(
        "vitaai_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("patient_id", sa.Uuid(),
                  sa.ForeignKey("vitaai_patient_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint(f"status IN {STATES}", name="ck_vitaai_document_status"),
    )
    op.create_index("ix_vitaai_documents_patient_id", "vitaai_documents", ["patient_id"])
    op.create_table(
        "vitaai_processing_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(),
                  sa.ForeignKey("vitaai_documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint(f"status IN {STATES}", name="ck_vitaai_job_status"),
    )
    op.create_index("ix_vitaai_processing_jobs_document_id", "vitaai_processing_jobs", ["document_id"])
    if op.get_context().dialect.name == "postgresql":
        op.execute("""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vitaai') THEN
                    REVOKE ALL ON TABLE alembic_version FROM vitaai;
                END IF;
            END $$;
        """)


def downgrade():
    for table in ("vitaai_processing_jobs", "vitaai_documents", "vitaai_patient_profiles",
                  "vitaai_signup_challenges", "vitaai_accounts"):
        op.drop_table(table)
