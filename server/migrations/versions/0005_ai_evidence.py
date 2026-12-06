"""Add separate semantic vectors and source-bound generated replies."""

import sqlalchemy as sa
from alembic import op

from server.foundation.assistant_models import Vector


revision = "0005_ai_evidence"
down_revision = "0004_record_recency"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("vitaai_documents", sa.Column("analysis", sa.JSON()))
    for table in ("vitaai_document_chunks", "vitaai_knowledge_passages"):
        op.add_column(table, sa.Column("semantic_embedding", sa.Text().with_variant(Vector(384), "postgresql")))
        op.add_column(table, sa.Column("semantic_model", sa.String(160)))
    op.add_column("vitaai_conversation_messages", sa.Column("generated_reply", sa.JSON()))
    op.add_column("vitaai_conversation_messages", sa.Column("source_digest", sa.String(64)))


def downgrade():
    op.drop_column("vitaai_conversation_messages", "source_digest")
    op.drop_column("vitaai_conversation_messages", "generated_reply")
    for table in ("vitaai_document_chunks", "vitaai_knowledge_passages"):
        op.drop_column(table, "semantic_model")
        op.drop_column(table, "semantic_embedding")
    op.drop_column("vitaai_documents", "analysis")
