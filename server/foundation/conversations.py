import re
from time import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answering import (
    MESSAGES, PROMPT_VERSION, ModelUnavailable, SelectionError, guardrail, redact_unsafe_passages, rerank,
)
from .assistant_models import AnswerCitation, Conversation, ConversationMessage
from .dependencies import CurrentAccount, Database
from .records import owned_documents
from .models import Document
from .retrieval import Evidence, find_lab_values, resolve_evidence, retrieve_general, retrieve_private


router = APIRouter(prefix="/conversations", tags=["assistant"])
FOLLOW_UP = re.compile(
    r"\b(?:it|its|that|those|these|the same|from before|and the|what about the)\b"
    r"|^(?:what|which) (?:was|is|were|are) (?:the )?(?:value|result|unit|range)\b", re.I,
)
PERSONAL = re.compile(r"\b(?:my|mine|myself|in (?:this|the) report|from (?:this|the) report)\b", re.I)
NUMERIC = re.compile(
    r"\b(?:value|result|level|unit|reference range|how (?:much|high|low)|number)s?\b", re.I,
)
IMAGING = re.compile(r"\b(?:x[\s-]?rays?|mri|ct scan|radiolog\w*|brain)\b", re.I)
SUMMARY = re.compile(r"^(?:please )?(?:summari[sz]e|show)(?:\b|$)", re.I)
ANSWER_CAP = 2


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1200)
    scope: Literal["auto", "general", "records"] = "auto"
    document_id: UUID | None = None


def require_conversation(db: Session, account_id: UUID, conversation_id: UUID, *, lock=False):
    statement = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.account_id == account_id
    )
    if lock:
        statement = statement.with_for_update()
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


def last_subject(db: Session, conversation_id: UUID):
    return db.scalar(
        select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.role == "user", ConversationMessage.subject.is_not(None),
        ).order_by(ConversationMessage.sequence.desc()).limit(1)
    )


def context(db: Session, account_id: UUID, conversation_id: UUID, payload: Question):
    if payload.scope == "general" and payload.document_id:
        raise HTTPException(422, "A general question cannot select a private report")
    prior = last_subject(db, conversation_id) if FOLLOW_UP.search(payload.question) else None
    inherited = prior is not None and (
        payload.scope == "auto" or payload.scope == prior.scope
    ) and (payload.document_id is None or payload.document_id == prior.document_context)
    document_id = payload.document_id or (prior.document_context if inherited else None)
    if payload.document_id or (PERSONAL.search(payload.question) and payload.scope == "auto"):
        scope = "records"
    elif payload.scope != "auto":
        scope = payload.scope
    else:
        scope = prior.scope if inherited else "general"
    subject = prior.subject if inherited else payload.question
    query = f"{subject}\n{payload.question}"[:1800] if inherited else payload.question
    if document_id is not None:
        document = db.scalar(owned_documents(account_id).where(Document.id == document_id))
        if document is None:
            if payload.document_id:
                raise HTTPException(404, "Document not found")
            return scope, document_id, subject, query, "source_removed"
        if document.status in ("queued", "processing"):
            return scope, document_id, subject, query, "report_processing"
        if document.status == "failed":
            return scope, document_id, subject, query, "report_failed"
    return scope, document_id, subject, query, None


def choose_evidence(
    request: Request, db: Session, account_id: UUID, payload: Question,
    scope: str, document_id: UUID | None, query: str,
) -> tuple[str, list[Evidence]]:
    if scope == "records":
        labs = redact_unsafe_passages(find_lab_values(db, account_id, query, document_id))
        if len(labs) > 1:
            return "ambiguous", []
        if len(labs) == 1:
            return "evidence", labs
        if NUMERIC.search(payload.question):
            return "insufficient", []
        candidates = retrieve_private(db, account_id, query, document_id)
    else:
        candidates = retrieve_general(db, query)
    candidates = redact_unsafe_passages(candidates)
    if not candidates:
        if scope == "records" and IMAGING.search(payload.question):
            return "imaging_no_report", []
        if document_id is not None:
            return "report_no_match", []
        return "insufficient", []
    settings = request.app.state.settings
    model = request.app.state.assistant_model
    if settings.rag_embedding_model and len(candidates) > 1:
        try:
            candidates = rerank(model, settings.rag_embedding_model, query, candidates)
        except SelectionError:
            # The default retrieval order is available independently of the optional reranker.
            pass
    if settings.rag_answer_model:
        try:
            candidates = model.select(settings.rag_answer_model, query, candidates)
        except ModelUnavailable:
            return "model_unavailable", []
        except SelectionError:
            return "invalid_evidence", []
    else:
        candidates = candidates[:ANSWER_CAP if SUMMARY.search(payload.question) else 1]
    return ("evidence", candidates) if candidates else ("insufficient", [])


def source_link(message_id: UUID, evidence: Evidence, position: int) -> AnswerCitation:
    keys = {"document": "document_chunk_id", "knowledge": "knowledge_passage_id", "lab": "lab_result_id"}
    return AnswerCitation(message_id=message_id, position=position, **{keys[evidence.kind]: evidence.id})


def citation_source(citation: AnswerCitation):
    if citation.document_chunk_id:
        return citation.document_chunk_id, "document"
    if citation.knowledge_passage_id:
        return citation.knowledge_passage_id, "knowledge"
    return citation.lab_result_id, "lab"


def answer_text(kind: str, evidence: list[Evidence]) -> str:
    if kind != "evidence":
        return MESSAGES[kind]
    if len(evidence) == 1 and evidence[0].lab is not None:
        entry = evidence[0]
        lab = entry.lab
        amount = f"{lab['value']} {lab['unit']}" if lab["unit"] else lab["value"]
        if entry.uncertain:
            return f"The extracted text appears to list {lab['name']} as {amount}. OCR can misread characters. You can compare it with the cited page."
        label = "Your correction lists" if entry.corrected else "Your report lists"
        return f"{label} {lab['name']} as {amount}."
    return "\n\n".join(
        f"Uncertain extracted text:\n{entry.text}" if entry.uncertain else entry.text for entry in evidence
    )


def response_message(message: ConversationMessage, kind=None, evidence=()):
    response = {
        "id": message.id, "sequence": message.sequence, "role": message.role,
        "scope": message.scope, "document_id": message.document_context,
    }
    if message.role == "user":
        return {**response, "question": message.question}
    evidence = list(evidence)
    status = "needs_review" if kind == "evidence" and any(item.uncertain for item in evidence) else kind
    return {
        **response, "status": status, "answer": answer_text(kind, evidence), "prompt_version": message.prompt_version,
        "citations": [
            {
                "source_id": item.id, "kind": item.kind, "title": item.title, "excerpt": item.text,
                "document_id": item.document_id, "page": item.page, "uncertain": item.uncertain,
                "url": item.url, "publisher": item.publisher, "version": item.version,
                "lab": item.lab, "corrected": item.corrected,
            }
            for item in evidence
        ],
    }


@router.post("", status_code=201)
def create_conversation(db: Database, account: CurrentAccount):
    record = Conversation(account_id=account.id, created_at=int(time()))
    db.add(record)
    db.commit()
    return {"id": record.id, "created_at": record.created_at}


@router.get("")
def conversations(
    db: Database, account: CurrentAccount, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    records = db.scalars(
        select(Conversation).where(Conversation.account_id == account.id)
        .order_by(Conversation.created_at.desc(), Conversation.id).offset(offset).limit(limit)
    )
    return [{"id": item.id, "created_at": item.created_at} for item in records]


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, db: Database, account: CurrentAccount):
    record = require_conversation(db, account.id, conversation_id, lock=True)
    db.delete(record)
    db.commit()
    return Response(status_code=204)


@router.get("/{conversation_id}/messages")
def messages(
    conversation_id: UUID, db: Database, account: CurrentAccount,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=40)] = 20,
):
    require_conversation(db, account.id, conversation_id)
    statement = select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id)
    if before is not None:
        statement = statement.where(ConversationMessage.sequence < before)
    history = db.scalars(statement.order_by(ConversationMessage.sequence.desc()).limit(limit)).all()
    response = []
    for message in reversed(history):
        if message.role == "user" or message.answer_kind != "evidence":
            response.append(response_message(message, message.answer_kind))
            continue
        citations = db.scalars(
            select(AnswerCitation).where(AnswerCitation.message_id == message.id).order_by(AnswerCitation.position)
        )
        evidence = redact_unsafe_passages([
            item for ref in citations if (item := resolve_evidence(db, account.id, *citation_source(ref)))
        ])
        response.append(response_message(message, "evidence" if evidence else "source_removed", evidence))
    return response


@router.post("/{conversation_id}/messages", status_code=201, max_body_size=16 * 1024)
def add_message(
    conversation_id: UUID, payload: Question, request: Request, db: Database, account: CurrentAccount
):
    conversation = require_conversation(db, account.id, conversation_id, lock=True)
    scope, document_id, subject, query, missing = context(db, account.id, conversation_id, payload)
    guarded = guardrail(payload.question)
    if guarded or missing:
        kind, evidence = guarded or missing, []
        subject = None
    else:
        kind, selected = choose_evidence(request, db, account.id, payload, scope, document_id, query)
        resolved = {}
        # Revalidate ownership after inference and lock multiple documents in a consistent order.
        for original in sorted(selected, key=lambda item: (str(item.document_id), str(item.id))):
            resolved[original.id] = resolve_evidence(
                db, account.id, original.id, original.kind, lock=True,
            )
        evidence = redact_unsafe_passages([
            resolved[item.id] for item in selected if resolved[item.id] is not None
        ])
        if selected and len(evidence) != len(selected):
            kind, evidence = "source_removed", []
    if evidence and scope == "records" and document_id is None:
        source_documents = {item.document_id for item in evidence}
        if len(source_documents) == 1:
            document_id = next(iter(source_documents))
    sequence = conversation.next_sequence
    conversation.next_sequence += 2
    user_message = ConversationMessage(
        conversation_id=conversation.id, sequence=sequence, role="user", question=payload.question,
        scope=scope, document_context=document_id, subject=subject,
    )
    answer = ConversationMessage(
        conversation_id=conversation.id, sequence=sequence + 1, role="assistant", answer_kind=kind,
        scope=scope, document_context=document_id, prompt_version=PROMPT_VERSION,
    )
    db.add_all([user_message, answer])
    db.flush()
    db.add_all([source_link(answer.id, item, rank) for rank, item in enumerate(evidence, 1)])
    response = {"user": response_message(user_message), "assistant": response_message(answer, kind, evidence)}
    db.commit()
    return response
