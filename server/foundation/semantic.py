import json
import math
import os
from urllib.request import Request

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .answering import LocalModel, SelectionError
from .assistant_models import DocumentChunk, KnowledgePassage
from .database import create_database_engine
from .embeddings import VECTOR_DIMENSIONS
from .models import Document, DocumentPage


class SemanticEmbedding:
    def __init__(self, url: str, model: str, revision: str):
        if not revision or len(model) + len(revision) > 158:
            raise ValueError("Set the pinned semantic model revision")
        self.model = model
        self.revision = revision
        self.model_id = f"{model}@{revision}"
        self.client = LocalModel(url)

    def vectors(self, inputs: list[str]) -> list[list[float]]:
        try:
            with self.client.http.open(Request(self.client.base_url + "/api/tags"), timeout=3) as response:
                tags = json.loads(response.read(100_000))["models"]
        except (OSError, ValueError, KeyError, TypeError):
            raise SelectionError("Semantic model metadata unavailable") from None
        if not any(item.get("name") == self.model and item.get("digest") == self.revision for item in tags):
            raise SelectionError("The installed semantic model revision changed")
        vectors = self.client.embed(self.model, inputs, timeout=18)
        if any(len(vector) != VECTOR_DIMENSIONS or not math.hypot(*vector) for vector in vectors):
            raise SelectionError("The index requires nonzero 384-dimensional vectors")
        return vectors

    def literals(self, inputs: list[str]) -> list[str]:
        return [json.dumps(vector, separators=(",", ":"), allow_nan=False) for vector in self.vectors(inputs)]


def configured_embedder(url: str, model: str, revision: str):
    return SemanticEmbedding(url, model, revision) if model else None


def reindex(db: Session, embedder: SemanticEmbedding, model):
    statement = select(model)
    if model is DocumentChunk:
        statement = statement.join(DocumentPage).join(Document).where(Document.deleted_at.is_(None))
    pending = or_(model.semantic_model.is_(None), model.semantic_model != embedder.model_id,
                  model.semantic_embedding.is_(None))
    total = 0
    while rows := db.scalars(statement.where(pending).order_by(model.id).limit(24)).all():
        vectors = embedder.literals([row.text for row in rows])
        for row, vector in zip(rows, vectors, strict=True):
            row.semantic_embedding = vector
            row.semantic_model = embedder.model_id
        db.commit()
        total += len(rows)
    return total


def main():
    embedder = configured_embedder(os.environ["RAG_MODEL_URL"], os.environ["SEMANTIC_MODEL"],
                                   os.environ["SEMANTIC_MODEL_REVISION"])
    if embedder is None:
        raise SystemExit("Set SEMANTIC_MODEL and SEMANTIC_MODEL_REVISION")
    with Session(create_database_engine(os.environ["DATABASE_URL"], hide_parameters=True)) as db:
        print(f"Indexed public passages: {reindex(db, embedder, KnowledgePassage)}")
        print(f"Indexed private chunks: {reindex(db, embedder, DocumentChunk)}")


if __name__ == "__main__":
    main()
