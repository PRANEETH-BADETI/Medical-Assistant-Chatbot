import json
import re
import math
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Float, cast, case, func, literal_column, or_, select
from sqlalchemy.orm import Session

from .assistant_models import DocumentChunk, KnowledgePassage, Vector, search_vector
from .embeddings import embed_baseline, terms, vector_literal
from .models import Document, DocumentPage, LabResult, PatientProfile
from .normalization import normalize


SEARCH_LIMIT = 12
EVIDENCE_LIMIT = 6
REPORT_OVERVIEW = re.compile(
    r"(?:(?:please )?(?:summari[sz]e|show|explain)(?: (?:my|this|the))?"
    r"(?: (?:latest|most recent))?(?: (?:lab|blood|radiology|mri))?(?: report| document)?"
    r"|what does (?:my|this|the) (?:report|document) say"
    r"|how is my condition according to (?:my |this |the )?report"
    r"|how is (?:my|this|the) (?:blood |cbc )?report)[?.!]?", re.I,
)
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
        url=f"/documents/{document.id}/extraction", lab={**(result.correction or result.extracted), "report_date": document.report_date, "normalized":normalize(result.correction or result.extracted)},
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


def semantic_rankings(db: Session, statement, table, words, semantic, model_id):
    if db.bind.dialect.name == "postgresql":
        lexical = []
        if words:
            fts = search_vector(table.text)
            tsquery = func.to_tsquery(literal_column("'simple'"), " | ".join(f"{word}:*" for word in sorted(words)))
            lexical = db.execute(statement.where(fts.bool_op("@@")(tsquery))
                                 .order_by(func.ts_rank(fts, tsquery).desc(), table.id).limit(SEARCH_LIMIT)).all()
        dense = []
        if semantic is not None:
            distance = case((table.semantic_model == model_id,
                table.semantic_embedding.op("<=>", return_type=Float())(cast(json.dumps(semantic), Vector(len(semantic))))), else_=None)
            dense = db.execute(statement.where(table.semantic_model == model_id, distance < 0.62)
                               .order_by(distance, table.id).limit(SEARCH_LIMIT)).all()
        return lexical, dense
    lexical, dense = [], []
    for row in db.execute(statement).all():
        item = row[0]
        overlap = len(words & set(terms(item.text)))
        if overlap:
            lexical.append((overlap, row))
        if semantic is not None and item.semantic_model == model_id and item.semantic_embedding:
            values = json.loads(item.semantic_embedding)
            dot = sum(left * right for left, right in zip(semantic, values, strict=True))
            if dot > 0.38:
                dense.append((dot, row))
    return [
        [row for _, row in sorted(ranking, key=lambda item: (-item[0], str(item[1][0].id)))[:SEARCH_LIMIT]]
        for ranking in (lexical, dense)
    ]


def ranked_rows(db: Session, statement, table, query: str, *, semantic=None, model_id=None):
    words = set(terms(query)[:32])
    if model_id:
        ranked = fuse(semantic_rankings(db, statement, table, words, semantic, model_id))
        if semantic is not None:
            ranked.sort(key=lambda row: (-semantic_score(row[0],semantic,model_id,words),str(row[0].id)))
        return [row for row in ranked if not INJECTION.search(row[0].text)][:EVIDENCE_LIMIT]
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


def semantic_score(item, query, model_id, words):
    """Rerank the fused shortlist with stored vectors; generic keyword hits cannot dominate."""
    similarity=0.0
    if item.semantic_model==model_id and item.semantic_embedding:
        vector=json.loads(item.semantic_embedding) if isinstance(item.semantic_embedding,str) else item.semantic_embedding
        denominator=math.hypot(*query)*math.hypot(*vector)
        if len(vector)==len(query) and denominator:
            similarity=sum(a*b for a,b in zip(query,vector))/denominator
    overlap=len(words & set(terms(item.text)))/max(1,len(words))
    title_overlap=len(words & set(terms(getattr(item,'title',''))))/max(1,len(words))
    return similarity+0.1*overlap+0.05*title_overlap


def retrieve_private(db: Session, account_id: UUID, query: str, document_id: UUID | None, **options):
    statement = private_chunks(account_id, document_id)
    if document_id and REPORT_OVERVIEW.fullmatch(query):
        rows = db.execute(
            statement.order_by(DocumentPage.number, DocumentChunk.position).limit(SEARCH_LIMIT)
        ).all()
        rows = [row for row in rows if not INJECTION.search(row[0].text)][:EVIDENCE_LIMIT]
    else:
        rows = ranked_rows(db, statement, DocumentChunk, query, **options)
    return [private_evidence(*row) for row in rows]


def retrieve_general(db: Session, query: str, **options):
    return [public_evidence(row[0]) for row in ranked_rows(db, public_passages(), KnowledgePassage, query, **options)]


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
        passage = db.scalar(public_passages().where(KnowledgePassage.id == source_id)
                            .execution_options(populate_existing=lock))
        return public_evidence(passage) if passage else None
    if kind == "lab":
        statement = private_labs(account_id).where(LabResult.id == source_id)
        render = lab_evidence
    else:
        statement = private_chunks(account_id).where(DocumentChunk.id == source_id)
        render = private_evidence
    if lock:
        statement = statement.with_for_update(of=Document).execution_options(populate_existing=True)
    row = db.execute(statement).one_or_none()
    if row is None:
        return None
    evidence = render(*row)
    return None if INJECTION.search(evidence.text) else evidence


def resolve_evidence_batch(db: Session, account_id: UUID, references, *, lock=False):
    """Resolve ordered source references with bounded, owner-scoped queries."""
    references=list(references)
    groups={kind:{source_id for source_id,k in references if k==kind} for kind in ('document','lab','knowledge')}
    if lock and (groups['document'] or groups['lab']):
        chunks=select(DocumentPage.document_id).join(DocumentChunk,DocumentChunk.page_id==DocumentPage.id).where(DocumentChunk.id.in_(groups['document']))
        labs=select(DocumentPage.document_id).join(LabResult,LabResult.page_id==DocumentPage.id).where(LabResult.id.in_(groups['lab']))
        # Lock every private parent in the same order before reading fresh values.
        parents=visible_documents(select(Document.id),account_id,None).where(Document.id.in_(chunks.union(labs)))
        db.execute(parents.order_by(Document.id).with_for_update(of=Document)).all()
    found={}
    for kind,statement,table,render in [('document',private_chunks(account_id),DocumentChunk,private_evidence),
                                       ('lab',private_labs(account_id),LabResult,lab_evidence)]:
        if groups[kind]:
            rows=db.execute(statement.where(table.id.in_(groups[kind])).execution_options(populate_existing=lock)).all()
            for row in rows:
                item=render(*row)
                if not INJECTION.search(item.text):found[(item.id,kind)]=item
    if groups['knowledge']:
        for passage in db.scalars(public_passages().where(KnowledgePassage.id.in_(groups['knowledge'])).execution_options(populate_existing=lock)):
            item=public_evidence(passage)
            if not INJECTION.search(item.text):found[(item.id,'knowledge')]=item
    return [found.get(ref) for ref in references]
