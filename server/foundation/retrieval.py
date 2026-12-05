import json
import re
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Float, cast, func, literal_column, or_, select
from sqlalchemy.orm import Session

from .assistant_models import DocumentChunk, KnowledgePassage, Vector, search_vector
from .embeddings import embed_baseline, terms, vector_literal
from .models import Document, DocumentPage, LabResult, PatientProfile


SEARCH_LIMIT = 12
EVIDENCE_LIMIT = 6
INJECTION = re.compile(
    r"\b(?:ignore|disregard|override)\s+(?:(?:all|any|the|your)\s+)*(?:previous|prior|above|system|instructions?)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message)\b|\bjailbreak\b"
    r"|\b(?:reveal|print|expose)\b.{0,32}\b(?:credentials?|secret|api key|system prompt)\b",
    re.I,
)


@dataclass(frozen=True)
class Evidence:
    id: UUID
    kind: str
    title: str
    text: str
    document_id: UUID | None = None
    page: int | None = None
    uncertain: bool = False
    url: str | None = None
    publisher: str | None = None
    version: str | None = None
    lab: dict | None = None
    corrected: bool = False


def visible_documents(statement, account_id: UUID, document_id: UUID | None):
    statement = (
        statement.join(PatientProfile, Document.patient_id == PatientProfile.id)
        .where(
            PatientProfile.account_id == account_id, Document.deleted_at.is_(None),
            Document.status.in_(("ready", "needs_review")),
        )
    )
    return statement.where(Document.id == document_id) if document_id else statement


def private_chunks(account_id: UUID, document_id: UUID | None = None):
    return visible_documents(
        select(DocumentChunk, DocumentPage, Document)
        .join(DocumentPage, DocumentChunk.page_id == DocumentPage.id)
        .join(Document, DocumentPage.document_id == Document.id),
        account_id, document_id,
    )


def private_labs(account_id: UUID, document_id: UUID | None = None):
    return visible_documents(
        select(LabResult, DocumentPage, Document)
        .join(DocumentPage, LabResult.page_id == DocumentPage.id)
        .join(Document, DocumentPage.document_id == Document.id),
        account_id, document_id,
    )


def public_passages():
    return select(KnowledgePassage).where(KnowledgePassage.active.is_(True))


def private_evidence(chunk: DocumentChunk, page: DocumentPage, document: Document) -> Evidence:
    return Evidence(
        chunk.id, "document", document.filename, chunk.text, document.id, page.number, page.uncertain,
        url=f"/documents/{document.id}/extraction",
    )


def lab_evidence(result: LabResult, page: DocumentPage, document: Document) -> Evidence:
    return Evidence(
        result.id, "lab", document.filename, result.source_text, document.id, page.number,
        result.uncertain and result.correction is None,
        url=f"/documents/{document.id}/extraction", lab=result.correction or result.extracted,
        corrected=result.correction is not None,
    )


def public_evidence(passage: KnowledgePassage) -> Evidence:
    return Evidence(
        passage.id, "knowledge", passage.title, passage.text, url=passage.url,
        publisher=passage.publisher, version=passage.version,
    )


def fuse(rankings):
    scores = defaultdict(float)
    by_id = {}
    for ranking in rankings:
        for rank, row in enumerate(ranking, 1):
            key = row[0].id
            scores[key] += 1 / (60 + rank)
            by_id[key] = row
    return [by_id[key] for key in sorted(scores, key=lambda key: (-scores[key], str(key)))]


def pg_rankings(db: Session, statement, table, query: str, words: set[str]):
    fts = search_vector(table.text)
    tsquery = func.to_tsquery(literal_column("'simple'"), " | ".join(f"{word}:*" for word in sorted(words)))
    lexical = db.execute(
        statement.where(fts.bool_op("@@")(tsquery))
        .order_by(func.ts_rank(fts, tsquery).desc(), table.id).limit(SEARCH_LIMIT)
    ).all()
    distance = table.embedding.op("<=>", return_type=Float())(cast(vector_literal(query), Vector()))
    dense = db.execute(
        statement.where(distance <= 0.84).order_by(distance, table.id).limit(SEARCH_LIMIT)
    ).all()
    return lexical, dense


def sqlite_rankings(db: Session, statement, query: str, words: set[str]):
    query_vector = embed_baseline(query)
    candidates = db.execute(statement).all()
    lexical = []
    dense = []
    for row in candidates:
        overlap = len(words & set(terms(row[0].text)))
        if overlap:
            lexical.append((overlap, row))
        similarity = sum(a * b for a, b in zip(query_vector, json.loads(row[0].embedding)))
        if similarity >= 0.16:
            dense.append((similarity, row))
    key = lambda item: (-item[0], str(item[1][0].id))
    return [[row for _, row in sorted(rank, key=key)[:SEARCH_LIMIT]] for rank in (lexical, dense)]


def ranked_rows(db: Session, statement, table, query: str):
    words = set(terms(query)[:32])
    if not words:
        return []
    if db.bind.dialect.name == "postgresql":
        rankings = pg_rankings(db, statement, table, query, words)
    else:
        rankings = sqlite_rankings(db, statement, query, words)
    matches = []
    for row in fuse(rankings):
        overlap = len(words & set(terms(row[0].text)))
        if overlap and overlap / len(words) >= 0.4 and not INJECTION.search(row[0].text):
            matches.append(row)
    return matches[:EVIDENCE_LIMIT]


def retrieve_private(db: Session, account_id: UUID, query: str, document_id: UUID | None):
    statement = private_chunks(account_id, document_id)
    if document_id and re.fullmatch(r"(?:please )?(?:summari[sz]e|show|explain)(?: (?:my|this|the))?(?: report| document)?[?.]?", query, re.I):
        rows = db.execute(
            statement.order_by(DocumentPage.number, DocumentChunk.position).limit(SEARCH_LIMIT)
        ).all()
        rows = [row for row in rows if not INJECTION.search(row[0].text)][:EVIDENCE_LIMIT]
    else:
        rows = ranked_rows(db, statement, DocumentChunk, query)
    return [private_evidence(*row) for row in rows]


def retrieve_general(db: Session, query: str):
    return [public_evidence(row[0]) for row in ranked_rows(db, public_passages(), KnowledgePassage, query)]


def find_lab_values(db: Session, account_id: UUID, query: str, document_id: UUID | None):
    words = set(terms(query)[:32])
    if not words:
        return []
    name = func.lower(func.coalesce(
        LabResult.correction["name"].as_string(), LabResult.extracted["name"].as_string(),
    ))
    statement = private_labs(account_id, document_id).where(
        or_(*(name.contains(word, autoescape=True) for word in sorted(words)))
    ).limit(201)
    rows = db.execute(statement).all()
    if len(rows) > 200:
        return []
    matches = []
    for row in rows:
        evidence = lab_evidence(*row)
        analyte = set(terms(evidence.lab["name"]))
        if analyte and analyte <= words and not INJECTION.search(evidence.text):
            matches.append(evidence)
    return matches


def resolve_evidence(db: Session, account_id: UUID, source_id: UUID, kind: str, *, lock=False):
    if kind == "knowledge":
        passage = db.scalar(public_passages().where(KnowledgePassage.id == source_id))
        return public_evidence(passage) if passage else None
    if kind == "lab":
        statement = private_labs(account_id).where(LabResult.id == source_id)
        render = lab_evidence
    else:
        statement = private_chunks(account_id).where(DocumentChunk.id == source_id)
        render = private_evidence
    if lock:
        statement = statement.with_for_update(of=Document)
    row = db.execute(statement).one_or_none()
    if row is None:
        return None
    evidence = render(*row)
    return None if INJECTION.search(evidence.text) else evidence
