"""Add conversations and separate private and curated retrieval tables."""

from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import sqlalchemy as sa
from alembic import op

from server.foundation.assistant_models import EMBEDDING_TYPE
from server.foundation.embeddings import page_passages, vector_literal


revision = "0003_assistant"
down_revision = "0002_documents"
branch_labels = None
depends_on = None


# Original summaries of the identified public-domain MedlinePlus medical-test pages.
KNOWLEDGE = (
    (
        "cbc", "Complete blood count (CBC)", "complete-blood-count-cbc",
        "A complete blood count, or CBC, measures several parts of blood. A CBC can report red "
        "blood cells, white blood cells, platelets, hemoglobin and hematocrit.",
    ),
    (
        "hemoglobin", "Hemoglobin test", "hemoglobin-test",
        "A hemoglobin test measures the amount of hemoglobin in blood. Hemoglobin is a protein "
        "in red blood cells that carries oxygen.",
    ),
    (
        "bmp", "Basic metabolic panel (BMP)", "basic-metabolic-panel-bmp",
        "A basic metabolic panel, or BMP, measures several substances in blood, including "
        "glucose, calcium and electrolytes. It also includes measures used to assess kidney function.",
    ),
    (
        "glucose", "Blood glucose test", "blood-glucose-test",
        "A blood glucose test measures glucose, a type of sugar, in the blood. The test comes in "
        "different forms, including tests taken after fasting.",
    ),
    (
        "reference-ranges", "How to understand your lab results", "how-to-understand-your-lab-results",
        "A laboratory reference range is an interval used to compare a test result. Reference "
        "ranges can vary across laboratories and methods. Use the range and units printed on the report.",
    ),
)


def upgrade():
    chunks = op.create_table(
        "vitaai_document_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("page_id", sa.Uuid(), sa.ForeignKey("vitaai_document_pages.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", EMBEDDING_TYPE, nullable=False),
        sa.UniqueConstraint("page_id", "position", name="uq_vitaai_chunk_position"),
    )
    knowledge = op.create_table(
        "vitaai_knowledge_passages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slug", sa.String(64), unique=True, nullable=False),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("publisher", sa.String(100), nullable=False),
        sa.Column("url", sa.String(300), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("license", sa.String(120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", EMBEDDING_TYPE, nullable=False),
    )
    op.create_table(
        "vitaai_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("vitaai_accounts.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("next_sequence", sa.Integer(), nullable=False),
    )
    op.create_index("ix_vitaai_conversations_account_id", "vitaai_conversations", ["account_id"])
    op.create_table(
        "vitaai_conversation_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("vitaai_conversations.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("question", sa.String(1200)),
        sa.Column("scope", sa.String(10), nullable=False),
        sa.Column("subject", sa.String(1200)),
        sa.Column("document_context", sa.Uuid()),
        sa.Column("answer_kind", sa.String(20)),
        sa.Column("prompt_version", sa.String(30)),
        sa.UniqueConstraint("conversation_id", "sequence", name="uq_vitaai_message_sequence"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_vitaai_message_role"),
    )
    op.create_table(
        "vitaai_answer_citations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("message_id", sa.Uuid(), sa.ForeignKey("vitaai_conversation_messages.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("document_chunk_id", sa.Uuid(), sa.ForeignKey("vitaai_document_chunks.id", ondelete="CASCADE")),
        sa.Column("knowledge_passage_id", sa.Uuid(),
                  sa.ForeignKey("vitaai_knowledge_passages.id", ondelete="CASCADE")),
        sa.Column("lab_result_id", sa.Uuid(), sa.ForeignKey("vitaai_lab_results.id", ondelete="CASCADE")),
        sa.UniqueConstraint("message_id", "position", name="uq_vitaai_citation_position"),
        sa.CheckConstraint(
            "(CASE WHEN document_chunk_id IS NULL THEN 0 ELSE 1 END + "
            "CASE WHEN knowledge_passage_id IS NULL THEN 0 ELSE 1 END + "
            "CASE WHEN lab_result_id IS NULL THEN 0 ELSE 1 END) = 1",
            name="ck_vitaai_citation_source",
        ),
    )
    for column in ("document_chunk_id", "knowledge_passage_id", "lab_result_id"):
        op.create_index(f"ix_vitaai_answer_citations_{column}", "vitaai_answer_citations", [column])

    sources = []
    for slug, title, path, passage in KNOWLEDGE:
        url = f"https://medlineplus.gov/lab-tests/{path}/"
        sources.append(dict(
            id=uuid5(NAMESPACE_URL, url), slug=slug, title=title, publisher="MedlinePlus (NLM)",
            url=url, version="2026-12-06", license="Public-domain source, VitaAI summary", active=True,
            text=passage, embedding=vector_literal(passage),
        ))
    op.bulk_insert(knowledge, sources)
    if not op.get_context().as_sql:
        connection = op.get_bind()
        pages = connection.execute(sa.text(
            "SELECT p.id, p.text FROM vitaai_document_pages p JOIN vitaai_documents d "
            "ON p.document_id = d.id WHERE d.deleted_at IS NULL"
        ))
        for batch in pages.partitions(50):
            rows = [
                dict(id=uuid4(), page_id=UUID(str(page.id)),
                     position=position, text=passage, embedding=vector_literal(passage))
                for page in batch for position, passage in enumerate(page_passages(page.text))
            ]
            if rows:
                connection.execute(chunks.insert(), rows)

    if op.get_context().dialect.name == "postgresql":
        for name, table in (("chunk", "vitaai_document_chunks"), ("knowledge", "vitaai_knowledge_passages")):
            op.create_index(f"ix_vitaai_{name}_search", table,
                            [sa.text("to_tsvector('simple', text)")], postgresql_using="gin")
        op.execute("""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vitaai') THEN
                    REVOKE INSERT, UPDATE, DELETE ON vitaai_knowledge_passages FROM vitaai;
                END IF;
            END $$;
        """)


def downgrade():
    for table in ("vitaai_answer_citations", "vitaai_conversation_messages", "vitaai_conversations",
                  "vitaai_knowledge_passages", "vitaai_document_chunks"):
        op.drop_table(table)
