from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint, Uuid, func, literal_column,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from .embeddings import VECTOR_DIMENSIONS
from .models import Base


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dimensions=VECTOR_DIMENSIONS):
        self.dimensions = dimensions

    def get_col_spec(self, **kwargs):
        return f"vector({self.dimensions})" if self.dimensions else "vector"


EMBEDDING_TYPE = Text().with_variant(Vector(), "postgresql")
SEMANTIC_TYPE = Text().with_variant(Vector(None), "postgresql")


def search_vector(column):
    return func.to_tsvector(literal_column("'simple'"), column)


class DocumentChunk(Base):
    __tablename__ = "vitaai_document_chunks"
    __table_args__ = (UniqueConstraint("page_id", "position", name="uq_vitaai_chunk_position"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    page_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_document_pages.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str] = mapped_column(EMBEDDING_TYPE)
    semantic_embedding: Mapped[str | None] = mapped_column(SEMANTIC_TYPE)
    semantic_model: Mapped[str | None] = mapped_column(String(160))


class KnowledgePassage(Base):
    __tablename__ = "vitaai_knowledge_passages"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(150))
    publisher: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(300))
    version: Mapped[str] = mapped_column(String(20))
    license: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str] = mapped_column(EMBEDDING_TYPE)
    semantic_embedding: Mapped[str | None] = mapped_column(SEMANTIC_TYPE)
    semantic_model: Mapped[str | None] = mapped_column(String(160))


for model, name in (
    (DocumentChunk, "ix_vitaai_chunk_search"),
    (KnowledgePassage, "ix_vitaai_knowledge_search"),
):
    table = model.__table__
    index = Index(name, search_vector(table.c.text), postgresql_using="gin").ddl_if(dialect="postgresql")
    table.append_constraint(index)


class Conversation(Base):
    __tablename__ = "vitaai_conversations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_accounts.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[int] = mapped_column(BigInteger)
    patient_id: Mapped[UUID | None] = mapped_column(ForeignKey("vitaai_patient_profiles.id", ondelete="CASCADE"), index=True)
    next_sequence: Mapped[int] = mapped_column(Integer, default=1)
    demo_session_digest: Mapped[str | None] = mapped_column(
        ForeignKey("vitaai_browser_sessions.digest", ondelete="CASCADE"), index=True
    )


class ConversationMessage(Base):
    __tablename__ = "vitaai_conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence", name="uq_vitaai_message_sequence"),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_vitaai_message_role"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_conversations.id", ondelete="CASCADE")
    )
    sequence: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(10))
    question: Mapped[str | None] = mapped_column(String(1200))
    scope: Mapped[str] = mapped_column(String(10))
    subject: Mapped[str | None] = mapped_column(String(1200))
    document_context: Mapped[UUID | None] = mapped_column(Uuid)
    answer_kind: Mapped[str | None] = mapped_column(String(20))
    prompt_version: Mapped[str | None] = mapped_column(String(30))
    generated_reply: Mapped[dict | None] = mapped_column(JSON)
    source_digest: Mapped[str | None] = mapped_column(String(64))


class AnswerCitation(Base):
    __tablename__ = "vitaai_answer_citations"
    __table_args__ = (
        UniqueConstraint("message_id", "position", name="uq_vitaai_citation_position"),
        CheckConstraint(
            "(CASE WHEN document_chunk_id IS NULL THEN 0 ELSE 1 END + "
            "CASE WHEN knowledge_passage_id IS NULL THEN 0 ELSE 1 END + "
            "CASE WHEN lab_result_id IS NULL THEN 0 ELSE 1 END) = 1",
            name="ck_vitaai_citation_source",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("vitaai_conversation_messages.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    document_chunk_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("vitaai_document_chunks.id", ondelete="CASCADE"), index=True
    )
    knowledge_passage_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("vitaai_knowledge_passages.id", ondelete="CASCADE"), index=True
    )
    lab_result_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("vitaai_lab_results.id", ondelete="CASCADE"), index=True
    )
