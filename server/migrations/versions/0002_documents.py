"""Store private originals, processing leases and page-level extraction."""

import sqlalchemy as sa
from alembic import op


revision = "0002_documents"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("vitaai_documents") as table:
        table.add_column(sa.Column("sha256", sa.String(64)))
        table.add_column(sa.Column("media_type", sa.String(32)))
        table.add_column(sa.Column("kind", sa.String(24)))
        table.add_column(sa.Column("report_date", sa.String(40)))
        table.add_column(sa.Column("deleted_at", sa.BigInteger()))
        table.create_unique_constraint("uq_vitaai_document_content", ["patient_id", "sha256"])
    with op.batch_alter_table("vitaai_processing_jobs") as table:
        table.add_column(sa.Column("error", sa.String(32)))
        table.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
        table.add_column(sa.Column("dispatch_after", sa.BigInteger(), nullable=False, server_default="0"))
        table.add_column(sa.Column("lease_until", sa.BigInteger(), nullable=False, server_default="0"))
        table.add_column(sa.Column("attempt_id", sa.Uuid()))
        table.create_unique_constraint("uq_vitaai_document_job", ["document_id"])
    op.create_table(
        "vitaai_document_pages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("vitaai_documents.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("uncertain", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("document_id", "number", name="uq_vitaai_page_number"),
    )
    op.create_table(
        "vitaai_lab_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("page_id", sa.Uuid(), sa.ForeignKey("vitaai_document_pages.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("extracted", sa.JSON(), nullable=False),
        sa.Column("correction", sa.JSON()),
        sa.Column("uncertain", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("ix_vitaai_lab_results_page_id", "vitaai_lab_results", ["page_id"])


def downgrade():
    op.drop_table("vitaai_lab_results")
    op.drop_table("vitaai_document_pages")
    with op.batch_alter_table("vitaai_processing_jobs") as table:
        table.drop_constraint("uq_vitaai_document_job", type_="unique")
        for column in ("attempt_id", "lease_until", "dispatch_after", "attempts", "error"):
            table.drop_column(column)
    with op.batch_alter_table("vitaai_documents") as table:
        table.drop_constraint("uq_vitaai_document_content", type_="unique")
        for column in ("deleted_at", "report_date", "kind", "media_type", "sha256"):
            table.drop_column(column)
