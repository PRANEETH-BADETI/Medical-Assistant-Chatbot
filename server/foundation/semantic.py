import json
import math
import os
from urllib.request import Request
from urllib.error import HTTPError

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .answering import LocalModel, SelectionError, ModelUnavailable, NoRedirect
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
    if os.getenv('EMBEDDING_PROVIDER') == 'gemini':
        return GoogleEmbedding(os.environ['GEMINI_API_KEY'])
    return SemanticEmbedding(url, model, revision) if model else None


class GoogleEmbedding:
    """Text-only 001, normalized 768 dimensions, separate query/document tasks."""
    model = 'gemini-embedding-001'
    model_id = 'gemini-embedding-001@768-retrieval-v1'

    def __init__(self, key):
        from urllib.request import build_opener, ProxyHandler
        self.key = key
        self.http = build_opener(ProxyHandler({}), NoRedirect)

    def vectors(self, inputs, *, document=False):
        if not inputs:
            return []
        if len(inputs) > 100 or any(not s.strip() or len(s.encode('utf-8')) > 8000 for s in inputs):
            raise SelectionError('Embedding request exceeds its text limit')
        # countTokens is non-billable. Add per-item padding for independent inputs,
        # then reserve before embedding. No automatic retries or reservation refunds.
        try:
            counted=Request('https://generativelanguage.googleapis.com/v1beta/models/'+self.model+':countTokens',
                data=json.dumps({'contents':[{'parts':[{'text':s} for s in inputs]}]}).encode(),
                headers={'Content-Type':'application/json','x-goog-api-key':self.key},method='POST')
            with self.http.open(counted,timeout=15) as response:
                tokens=json.loads(response.read(4096))['totalTokens']
            if type(tokens) is not int or tokens<0: raise ValueError()
        except HTTPError as error:
            error.close()
            raise SelectionError('Google embedding token count unavailable') from None
        except (OSError,ValueError,KeyError,TypeError):
            raise SelectionError('Google embedding token count unavailable') from None
        from .ai_budget import reserve
        reserve(self.model, tokens+32*len(inputs), 0)
        data={'requests':[{'model':'models/'+self.model, 'content':{'parts':[{'text':s}]},
            'taskType':'RETRIEVAL_DOCUMENT' if document else 'RETRIEVAL_QUERY',
            'outputDimensionality':768} for s in inputs]}
        request=Request('https://generativelanguage.googleapis.com/v1beta/models/'+self.model+':batchEmbedContents',
            data=json.dumps(data).encode(), method='POST',
            headers={'Content-Type':'application/json','x-goog-api-key':self.key})
        try:
            with self.http.open(request, timeout=35) as response:
                raw=response.read(4_000_001)
            if len(raw)>4_000_000: raise ValueError()
            vectors=[item['values'] for item in json.loads(raw)['embeddings']]
            if len(vectors)!=len(inputs): raise ValueError()
            normalized=[]
            for v in vectors:
                if len(v)!=768 or any(type(x) not in (int,float) or not math.isfinite(x) for x in v): raise ValueError()
                norm=math.hypot(*v)
                if not norm: raise ValueError()
                normalized.append([x/norm for x in v])
            return normalized
        except HTTPError as error:
            code=error.code; error.close()
            raise SelectionError(f'Google embedding HTTP {code}') from None
        except (OSError,ValueError,KeyError,TypeError):
            raise SelectionError('Google embedding unavailable or invalid') from None

    def literals(self, inputs):
        return [json.dumps(v,separators=(',',':'),allow_nan=False) for v in self.vectors(inputs,document=True)]


def reindex(db: Session, embedder: SemanticEmbedding, model, *, patient_id=None):
    statement = select(model)
    if model is DocumentChunk:
        statement = statement.join(DocumentPage).join(Document).where(Document.deleted_at.is_(None))
        if patient_id is not None:
            statement = statement.where(Document.patient_id == patient_id)
    pending = or_(model.semantic_model.is_(None), model.semantic_model != embedder.model_id,
                  model.semantic_embedding.is_(None))
    total = 0
    while rows := db.scalars(statement.where(pending).order_by(model.id).limit(64)).all():
        vectors = embedder.literals([row.text for row in rows])
        for row, vector in zip(rows, vectors, strict=True):
            row.semantic_embedding = vector
            row.semantic_model = embedder.model_id
        db.commit()
        total += len(rows)
    return total


def main():
    import argparse
    from uuid import UUID
    parser=argparse.ArgumentParser(description='Reindex public references or one explicitly authorized patient profile')
    parser.add_argument('--profile',type=UUID,help='Index only this private profile instead of public references')
    args=parser.parse_args()
    embedder = configured_embedder(os.environ["RAG_MODEL_URL"], os.environ["SEMANTIC_MODEL"],
                                   os.environ["SEMANTIC_MODEL_REVISION"])
    if embedder is None:
        raise SystemExit("Set SEMANTIC_MODEL and SEMANTIC_MODEL_REVISION")
    with Session(create_database_engine(os.environ["DATABASE_URL"], hide_parameters=True)) as db:
        if args.profile:
            print(f"Indexed selected private chunks: {reindex(db, embedder, DocumentChunk,patient_id=args.profile)}")
        else:
            print(f"Indexed public passages: {reindex(db, embedder, KnowledgePassage)}")


if __name__ == "__main__":
    main()
